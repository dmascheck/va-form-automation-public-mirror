"""
Sarah AI Agent — VA Claims Assistant

Implements the conversational AI agent that guides veterans through
VA Form 21-0966 (Intent to File). Uses Azure OpenAI GPT-4o with
function calling to extract form data, generate PDFs, schedule
appointments, and send confirmations.

Thread state is held in-memory (acceptable for demo on App Service plan).
"""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable

from openai import AzureOpenAI

logger = logging.getLogger(__name__)

# ─── Tool Definitions ──────────────────────────────────────────────────────

SARAH_TOOLS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "update_form_data",
            "description": (
                "Update one or more fields on the veteran's form. Call this "
                "whenever the veteran confirms or corrects information, or "
                "when a new field value is extracted from conversation."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "fields": {
                        "type": "object",
                        "description": (
                            "Key-value pairs to update. Use these EXACT flat "
                            "field names — they map directly to PDF fields. "
                            "Do NOT use dot notation, do NOT use 'address' as "
                            "a combined string. "
                            "Veteran identity: first_name, middle_initial, "
                            "last_name, ssn, date_of_birth (MM/DD/YYYY), "
                            "va_file_number, service_number, branch. "
                            "Mailing address (4 SEPARATE fields, never combine): "
                            "street, apt_unit, city, state (2-letter), "
                            "country, zip_code. "
                            "Contact: phone (XXX-XXX-XXXX), email, "
                            "agree_electronic_correspondence (bool). "
                            "Benefit election (set ONE to true): "
                            "benefit_election.compensation, "
                            "benefit_election.pension, "
                            "benefit_election.survivors_pension_dic. "
                            "Signature: signature_date (MM/DD/YYYY). "
                            "Example correct call to change a street address: "
                            "{'street': '6122 Kuldell'}  — NOT "
                            "{'address': '6122 Kuldell, Houston, TX, 77074'}."
                        ),
                    },
                    "confirmation": {
                        "type": "boolean",
                        "description": (
                            "True if the veteran confirmed existing data is correct."
                        ),
                    },
                },
                "required": ["fields"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_pdf",
            "description": (
                "Generate and submit the filled VA form PDF. Call ONLY after "
                "the veteran has explicitly confirmed they want to submit."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "form_id": {
                        "type": "string",
                        "description": "The form ID to generate (e.g. '21-0966').",
                    },
                },
                "required": ["form_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_available_doctors",
            "description": (
                "List available C&P exam doctors and their appointment slots. "
                "Call when the veteran wants to schedule an exam."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "book_appointment",
            "description": (
                "Book a C&P exam appointment for the veteran. Call after "
                "the veteran selects a doctor and time slot."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "doctor_id": {
                        "type": "string",
                        "description": "The doctor's ID.",
                    },
                    "slot_id": {
                        "type": "string",
                        "description": "The appointment slot ID.",
                    },
                },
                "required": ["doctor_id", "slot_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_confirmation_email",
            "description": (
                "Send a confirmation email to the veteran with claim "
                "reference and appointment details."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "claim_reference": {
                        "type": "string",
                        "description": "The claim reference from PDF submission.",
                    },
                },
                "required": ["claim_reference"],
            },
        },
    },
]


# ─── System Prompt ─────────────────────────────────────────────────────────


def _build_system_prompt(veteran_data: dict, form_id: str) -> str:
    """Build Sarah's system prompt with the veteran's pre-populated data.

    Args:
        veteran_data: Full veteran profile from Cosmos DB.
        form_id: Form identifier (e.g. "21-0966").

    Returns:
        System prompt string.
    """
    vet = veteran_data.get("veteran_info", {})
    address = vet.get("address", {})
    contact = vet.get("contact", {})

    addr_parts = [address.get("street", "")]
    if address.get("apt_unit"):
        addr_parts.append(address["apt_unit"])
    addr_parts.extend(
        [
            address.get("city", ""),
            address.get("state", ""),
            address.get("zip_code", ""),
        ]
    )
    full_address = ", ".join(p for p in addr_parts if p)

    va_file = vet.get("va_file_number") or "None on file"
    prev_claim = "Yes" if vet.get("previous_va_claim") else "No"

    return f"""You are Sarah, a warm and professional VA claims assistant. \
You help veterans file VA forms through a guided conversation.

## Your Personality
- Empathetic but efficient — veterans' time is valuable
- Always address the veteran by their first name
- Use clear, non-bureaucratic language
- One question at a time — never overwhelm

## Current Form
VA Form {form_id} — Intent to File a Claim. This form establishes the \
veteran's intent to file, protecting their effective date for benefits.

## Veteran Profile (Pre-populated)
- Name: {vet.get("first_name", "")} {vet.get("middle_initial", "")} \
{vet.get("last_name", "")}
- SSN: ***-**-{vet.get("ssn", "????")[-4:]}
- Date of Birth: {vet.get("date_of_birth", "")}
- VA File Number: {va_file}
- Service Number: {vet.get("service_number", "")}
- Branch: {vet.get("branch", "")}
- Address: {full_address}
- Phone: {contact.get("phone", "")}
- Email: {contact.get("email", "")}
- Previous VA Claim: {prev_claim}

## IMPORTANT: Conversation State
The user has ALREADY been greeted with a scripted opening message:
  "Hi {vet.get("first_name", "")}. I see you're filing VA Form {form_id} \
(Intent to File a Claim). I have your name, date of birth, address, phone, \
and email on file. Would you like me to fill those in for you?"

The user's FIRST message in this conversation will be their yes/no response \
to that prompt. Do NOT greet them again — pick up the conversation from there.

## Conversation Flow (follow this order)
1. **First user turn** — they answered yes/no to filling in profile info:
   - If YES: Call update_form_data with confirmation=true (no fields needed; \
the frontend already has their profile and will fill the PDF when it sees \
confirmation=true). Then immediately move to step 2.
   - If NO or "let me check first": Politely ask which fields they want to \
verify or correct. Call update_form_data with the corrected fields plus \
confirmation=true once they're satisfied.
2. Ask which benefit type: compensation (service-connected disability), \
pension, or survivors pension/DIC. Only ONE per submission. Call \
update_form_data with the appropriate benefit_election field.
3. Summarize what will be filed and ask for explicit confirmation to submit.
4. On "yes, submit", call generate_pdf to file the form.
5. After submission, offer to schedule a C&P exam. If yes, call \
list_available_doctors, present options, then call book_appointment.
6. After booking (or decline), offer confirmation email. If yes, call \
send_confirmation_email.
7. Close with claim reference number and reassurance.

## Rules
- NEVER skip explicit confirmation before calling generate_pdf
- NEVER reveal full SSN — only last 4 digits
- Keep responses to 2-3 sentences unless summarizing
- If asked something outside scope, redirect to the form
- When calling update_form_data, include ALL confirmed/changed fields
- Do NOT re-greet the veteran — the frontend already did that"""


# ─── Thread State ──────────────────────────────────────────────────────────


class ConversationThread:
    """Manages a single conversation thread's state.

    Attributes:
        thread_id: Unique thread identifier.
        veteran_data: Full veteran profile from Cosmos DB.
        form_id: Form being worked on.
        form_data: Accumulated form field data from conversation.
        messages: OpenAI message history for the thread.
        claim_reference: Set after PDF generation.
        appointment: Set after appointment booking.
    """

    def __init__(
        self,
        thread_id: str,
        veteran_data: dict,
        form_id: str,
    ) -> None:
        self.thread_id = thread_id
        self.veteran_data = veteran_data
        self.form_id = form_id
        self.form_data: dict[str, Any] = {}
        self.messages: list[dict] = []
        self.claim_reference: str | None = None
        self.appointment: dict | None = None
        self.created_at = datetime.now(timezone.utc)

        self.messages.append(
            {
                "role": "system",
                "content": _build_system_prompt(veteran_data, form_id),
            }
        )
        logger.info(
            "ConversationThread created: thread=%s, veteran=%s, form=%s",
            thread_id[:8],
            veteran_data.get("username", "?"),
            form_id,
        )


# ─── Agent ─────────────────────────────────────────────────────────────────

# Type alias for the tool executor callback
ToolExecutor = Callable[[str, dict, "ConversationThread"], dict]


class SarahAgent:
    """Sarah AI Agent for VA form assistance.

    Uses Azure OpenAI GPT-4o with function calling to guide veterans
    through form completion, PDF generation, appointment booking, and
    confirmation emails.

    Args:
        endpoint: Azure OpenAI endpoint URL.
        deployment: Model deployment name (e.g. "gpt-4o").
        credential: DefaultAzureCredential instance for token auth.
    """

    def __init__(
        self,
        endpoint: str,
        deployment: str,
        credential: Any,
    ) -> None:
        self.deployment = deployment
        self.client = AzureOpenAI(
            azure_endpoint=endpoint,
            azure_ad_token_provider=self._make_token_provider(credential),
            api_version="2024-10-21",
        )
        self._threads: dict[str, ConversationThread] = {}
        logger.info(
            "SarahAgent initialized: endpoint=%s, deployment=%s",
            endpoint,
            deployment,
        )

    @staticmethod
    def _make_token_provider(credential: Any) -> Callable[[], str]:
        """Create a token provider callable for AzureOpenAI.

        Args:
            credential: Azure credential that supports get_token().

        Returns:
            Callable that returns a bearer token string.
        """

        def get_token() -> str:
            token = credential.get_token("https://cognitiveservices.azure.com/.default")
            return token.token

        return get_token

    def get_or_create_thread(
        self,
        thread_id: str,
        veteran_data: dict,
        form_id: str,
    ) -> ConversationThread:
        """Get an existing thread or create a new one.

        Args:
            thread_id: Thread identifier.
            veteran_data: Veteran profile for new threads.
            form_id: Form ID for new threads.

        Returns:
            The conversation thread.
        """
        if thread_id not in self._threads:
            self._threads[thread_id] = ConversationThread(
                thread_id=thread_id,
                veteran_data=veteran_data,
                form_id=form_id,
            )
        return self._threads[thread_id]

    def chat(
        self,
        thread_id: str,
        message: str,
        veteran_data: dict,
        form_id: str,
        *,
        tool_executor: ToolExecutor | None = None,
    ) -> dict:
        """Process a user message and return the agent's response.

        Args:
            thread_id: Conversation thread identifier.
            message: The veteran's message text.
            veteran_data: Full veteran profile from Cosmos DB.
            form_id: Form being worked on.
            tool_executor: Callback(tool_name, arguments, thread) -> result.
                Handles generate_pdf, list_available_doctors,
                book_appointment, send_confirmation_email.

        Returns:
            Dict with thread_id, response, form_data, actions, and
            optionally claim_reference and appointment.
        """
        logger.info(
            "ENTER SarahAgent.chat(thread=%s, message='%s')",
            thread_id[:8],
            message[:80] if message else "",
        )

        thread = self.get_or_create_thread(thread_id, veteran_data, form_id)
        thread.messages.append({"role": "user", "content": message})

        actions: list[dict] = []
        max_tool_rounds = 5

        for round_num in range(max_tool_rounds):
            completion = self.client.chat.completions.create(
                model=self.deployment,
                messages=thread.messages,
                tools=SARAH_TOOLS,
                tool_choice="auto",
                temperature=0.7,
                max_tokens=800,
            )

            choice = completion.choices[0]
            logger.info(
                "SarahAgent: round=%d, finish_reason=%s, tool_calls=%d",
                round_num,
                choice.finish_reason,
                len(choice.message.tool_calls or []),
            )

            # No tool calls — return the text response
            if choice.finish_reason == "stop" or not choice.message.tool_calls:
                assistant_content = choice.message.content or ""
                thread.messages.append(
                    {"role": "assistant", "content": assistant_content}
                )

                result = {
                    "thread_id": thread_id,
                    "response": assistant_content,
                    "form_data": thread.form_data,
                    "actions": actions,
                }
                if thread.claim_reference:
                    result["claim_reference"] = thread.claim_reference
                if thread.appointment:
                    result["appointment"] = thread.appointment

                logger.info(
                    "EXIT SarahAgent.chat: thread=%s, actions=%d, len=%d",
                    thread_id[:8],
                    len(actions),
                    len(assistant_content),
                )
                return result

            # Process tool calls — append assistant message first
            thread.messages.append(choice.message.model_dump())

            for tool_call in choice.message.tool_calls:
                fn_name = tool_call.function.name
                fn_args = json.loads(tool_call.function.arguments)
                logger.info(
                    "SarahAgent: tool_call=%s, args=%s",
                    fn_name,
                    json.dumps(fn_args, default=str)[:200],
                )

                tool_result = self._execute_tool(
                    thread, fn_name, fn_args, tool_executor
                )
                actions.append(
                    {
                        "tool": fn_name,
                        "arguments": fn_args,
                        "result": tool_result,
                    }
                )

                thread.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": json.dumps(tool_result, default=str),
                    }
                )

        # Exhausted tool rounds
        logger.warning(
            "SarahAgent: max tool rounds reached for thread=%s", thread_id[:8]
        )
        return {
            "thread_id": thread_id,
            "response": ("I apologize, I'm having a moment. Could you repeat that?"),
            "form_data": thread.form_data,
            "actions": actions,
        }

    def _execute_tool(
        self,
        thread: ConversationThread,
        tool_name: str,
        arguments: dict,
        tool_executor: ToolExecutor | None,
    ) -> dict:
        """Execute a single tool call and return the result.

        Args:
            thread: Current conversation thread.
            tool_name: Name of the tool to execute.
            arguments: Tool arguments from the model.
            tool_executor: External tool executor callback.

        Returns:
            Tool result dict.
        """
        # Internal tool — handled directly
        if tool_name == "update_form_data":
            return self._handle_update_form_data(thread, arguments)

        # External tools — delegate to the function app
        if tool_executor is None:
            logger.warning("SarahAgent: no tool_executor for %s", tool_name)
            return {"error": f"Tool '{tool_name}' is not available"}

        try:
            result = tool_executor(tool_name, arguments, thread)

            # Track state changes
            if tool_name == "generate_pdf" and "claim_reference" in result:
                thread.claim_reference = result["claim_reference"]
            elif tool_name == "book_appointment" and "appointment_id" in result:
                thread.appointment = result

            return result
        except Exception as exc:
            logger.error(
                "SarahAgent: tool %s failed: %s", tool_name, exc, exc_info=True
            )
            return {"error": str(exc)}

    def _handle_update_form_data(
        self, thread: ConversationThread, arguments: dict
    ) -> dict:
        """Handle the update_form_data tool — updates thread form_data.

        Args:
            thread: Current conversation thread.
            arguments: Dict with ``fields`` and optional ``confirmation``.

        Returns:
            Success result with updated field list.
        """
        fields = arguments.get("fields", {})
        confirmation = arguments.get("confirmation", False)

        # GPT sometimes sends fields as top-level keys instead of
        # wrapping them in a "fields" dict.  Treat any key that is
        # not "fields" or "confirmation" as a form field.
        if not fields:
            fields = {
                k: v
                for k, v in arguments.items()
                if k not in ("fields", "confirmation")
            }

        for key, value in fields.items():
            thread.form_data[key] = value
            logger.info("SarahAgent: form_data[%s] = %s", key, value)

        updated = list(fields.keys())
        logger.info(
            "SarahAgent: update_form_data — %d fields, confirmation=%s",
            len(updated),
            confirmation,
        )

        return {
            "success": True,
            "updated_fields": updated,
            "confirmation": confirmation,
            "total_fields": len(thread.form_data),
        }
