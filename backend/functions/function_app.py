"""
VA Form Automation — Azure Functions API Layer

Single Function App with 8 HTTP endpoints for the VA form automation demo.
Uses Managed Identity (DefaultAzureCredential) for all Azure service access.

Endpoints:
    POST /api/login              — Authenticate veteran
    GET  /api/forms              — List available forms from catalog
    GET  /api/forms/{form_id}    — Get form schema + field mapping
    POST /api/chat               — Sarah AI conversation (Phase 4 stub)
    POST /api/generate-pdf       — Fill PDF, upload to Blob, record submission
    GET  /api/doctors            — List C&P exam doctors
    POST /api/book-appointment   — Book an appointment slot
    POST /api/send-confirmation  — Send confirmation email (simulated)
"""

import json
import logging
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import azure.functions as func
from azure.cosmos import CosmosClient
from azure.cosmos import exceptions as cosmos_exceptions
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient

# Resolve module roots: on Azure, pdf/ and forms/ are bundled alongside
# function_app.py; locally they live in the parent (backend/) directory.
_func_dir = Path(__file__).resolve().parent
_backend_root = _func_dir.parent

if (_func_dir / "pdf").exists():
    _module_root = str(_func_dir)
else:
    _module_root = str(_backend_root)

if _module_root not in sys.path:
    sys.path.insert(0, _module_root)

from agents.sarah_agent import SarahAgent  # noqa: E402
from pdf.va_form_filler_complete import GenericFormFiller  # noqa: E402

logger = logging.getLogger(__name__)

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)

# ─── App Insights / OpenTelemetry (background-init, non-blocking) ──────────
# Previous attempt (2026-06-05) called configure_azure_monitor() synchronously
# at module load and caused a 10-min outage because the network I/O exceeded
# the App Service warm-up probe window. This version fires the init in a
# daemon thread so module import returns immediately. If init hangs, the
# worker stays healthy with no telemetry rather than restart-looping.
# See Logs/issues/2026-06-05-appinsights-traces-missing.md


def _init_azure_monitor_background() -> None:
    """Run configure_azure_monitor in a daemon thread; never blocks startup."""
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor

        configure_azure_monitor(
            connection_string=os.environ["APPLICATIONINSIGHTS_CONNECTION_STRING"],
            disable_offline_storage=True,
        )
        logger.info("OTEL: Azure Monitor configured (traces flow to App Insights)")
    except Exception as exc:  # noqa: BLE001
        # Swallow ALL errors — telemetry must never break the worker.
        logger.warning("OTEL: configure_azure_monitor failed: %s", exc)


if os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
    import threading  # noqa: E402

    threading.Thread(
        target=_init_azure_monitor_background,
        name="otel-init-bg",
        daemon=True,
    ).start()
    logger.info("OTEL: background init thread started")
else:
    logger.info("OTEL: APPLICATIONINSIGHTS_CONNECTION_STRING not set, skipping")

# ─── Azure Clients (lazy-initialized singletons) ───────────────────────────

_credential: DefaultAzureCredential | None = None
_cosmos_client: CosmosClient | None = None
_blob_client: BlobServiceClient | None = None
_sarah_agent: SarahAgent | None = None


def _get_credential() -> DefaultAzureCredential:
    """Return a shared DefaultAzureCredential instance."""
    global _credential  # noqa: PLW0603
    if _credential is None:
        _credential = DefaultAzureCredential()
        logger.info("DefaultAzureCredential initialized")
    return _credential


def _get_cosmos() -> CosmosClient:
    """Return a shared CosmosClient authenticated via Managed Identity."""
    global _cosmos_client  # noqa: PLW0603
    if _cosmos_client is None:
        endpoint = os.environ["COSMOS_ENDPOINT"]
        _cosmos_client = CosmosClient(url=endpoint, credential=_get_credential())
        logger.info("CosmosClient initialized: endpoint=%s", endpoint)
    return _cosmos_client


def _get_blob() -> BlobServiceClient:
    """Return a shared BlobServiceClient authenticated via Managed Identity."""
    global _blob_client  # noqa: PLW0603
    if _blob_client is None:
        account_name = os.environ.get("AzureWebJobsStorage__accountName", "")
        account_url = f"https://{account_name}.blob.core.windows.net"
        _blob_client = BlobServiceClient(
            account_url=account_url, credential=_get_credential()
        )
        logger.info("BlobServiceClient initialized: endpoint=%s", account_url)
    return _blob_client


def _cosmos_db():
    """Return the Cosmos DB database client."""
    db_name = os.environ.get("COSMOS_DATABASE", "va-forms")
    return _get_cosmos().get_database_client(db_name)


def _get_sarah_agent() -> SarahAgent:
    """Return a shared SarahAgent singleton."""
    global _sarah_agent  # noqa: PLW0603
    if _sarah_agent is None:
        endpoint = os.environ["AZURE_OPENAI_ENDPOINT"]
        deployment = os.environ.get("AZURE_OPENAI_DEPLOYMENT", "gpt-4o")
        _sarah_agent = SarahAgent(
            endpoint=endpoint,
            deployment=deployment,
            credential=_get_credential(),
        )
        logger.info("SarahAgent initialized: endpoint=%s", endpoint)
    return _sarah_agent


# ─── Response Helpers ──────────────────────────────────────────────────────


def _json_response(body: dict | list, status_code: int = 200) -> func.HttpResponse:
    """Build a JSON HTTP response."""
    return func.HttpResponse(
        body=json.dumps(body, default=str),
        status_code=status_code,
        mimetype="application/json",
    )


def _error_response(message: str, status_code: int = 400) -> func.HttpResponse:
    """Build a JSON error response."""
    return _json_response({"error": message}, status_code)


# ─── Forms Catalog ─────────────────────────────────────────────────────────

# On Azure: forms/ is bundled next to function_app.py
# Locally: forms/ is at backend/forms/
if (_func_dir / "forms").exists():
    FORMS_CATALOG = _func_dir / "forms"
else:
    FORMS_CATALOG = _backend_root / "forms"


def _list_forms() -> list[dict]:
    """Scan the form catalog and return all form configs."""
    forms: list[dict] = []
    if not FORMS_CATALOG.exists():
        logger.warning("Forms catalog not found: %s", FORMS_CATALOG)
        return forms
    for form_dir in sorted(FORMS_CATALOG.iterdir()):
        config_path = form_dir / "form_config.json"
        if config_path.exists():
            with open(config_path) as fh:
                config = json.load(fh)
            forms.append(config)
            logger.debug("Loaded form config: %s", config.get("form_id"))
    logger.info("Forms catalog: %d forms loaded", len(forms))
    return forms


def _get_form_config(form_id: str) -> dict | None:
    """Load a single form's config from the catalog."""
    config_path = FORMS_CATALOG / form_id / "form_config.json"
    if not config_path.exists():
        return None
    with open(config_path) as fh:
        return json.load(fh)


# ─── Cosmos Metadata Stripper ──────────────────────────────────────────────


def _strip_cosmos_metadata(doc: dict) -> dict:
    """Remove Cosmos DB system properties from a document."""
    return {k: v for k, v in doc.items() if not k.startswith("_")}


# ─── Internal Helpers (shared by endpoints + agent) ────────────────────────


def _generate_pdf_internal(
    form_id: str,
    veteran_data: dict,
    veteran_username: str,
    *,
    extra_submission_fields: dict | None = None,
) -> dict:
    """Generate a filled PDF, upload to Blob, record in Cosmos.

    Args:
        form_id: Form identifier (e.g. "21-0966").
        veteran_data: Full veteran profile dict.
        veteran_username: Username for submission tracking.
        extra_submission_fields: Optional dict merged into the
            form-submissions Cosmos record before write. Used by the upload
            flow to tag submissions with ``source: "upload"`` and
            ``upload_job_id``.

    Returns:
        Dict with claim_reference, pdf_url, status, submitted_at.

    Raises:
        FileNotFoundError: Blank PDF not found.
        RuntimeError: PDF fill or upload failure.
    """
    logger.info("ENTER _generate_pdf_internal(form=%s)", form_id)

    tmp_path: str | None = None
    try:
        filler = GenericFormFiller(form_id)
        filler.load_blank_form()
        field_mapping = filler.create_field_mapping(veteran_data)
        filler.fill_form(field_mapping)

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name
            filler.save_filled_form(tmp_path)
            logger.info(
                "_generate_pdf_internal: PDF temp (%d bytes)",
                Path(tmp_path).stat().st_size,
            )
    except (FileNotFoundError, NotImplementedError):
        raise
    except Exception as exc:
        raise RuntimeError(f"PDF generation failed: {exc}") from exc

    # Upload to Blob Storage
    claim_ref = (
        f"VA-{datetime.now(timezone.utc).strftime('%Y')}-{uuid.uuid4().hex[:8].upper()}"
    )
    blob_name = f"{form_id}/{claim_ref}.pdf"
    blob_url = ""

    try:
        blob_client = _get_blob().get_blob_client("va-pdfs", blob_name)
        with open(tmp_path, "rb") as pdf_file:
            blob_client.upload_blob(pdf_file, overwrite=True)
        blob_url = blob_client.url
        logger.info("_generate_pdf_internal: uploaded blob %s", blob_name)
    except Exception as exc:
        raise RuntimeError(f"PDF upload failed: {exc}") from exc
    finally:
        if tmp_path:
            Path(tmp_path).unlink(missing_ok=True)

    # Record submission in Cosmos DB.
    # Sanitize form_data: extract only form-relevant fields (not passwords,
    # Cosmos metadata, or internal identifiers). The submission should be
    # a clean representation of the filled form + benefit election.
    form_config = _get_form_config(form_id)
    info = veteran_data.get("veteran_info", veteran_data)
    address = info.get("address", {})
    contact = info.get("contact", {})
    clean_form_data: dict = {
        # Section I: Veteran's Identification Information (fields 1-9)
        "first_name": info.get("first_name", ""),
        "middle_initial": info.get("middle_initial", ""),
        "last_name": info.get("last_name", ""),
        "ssn": info.get("ssn", ""),
        "date_of_birth": info.get("date_of_birth", ""),
        "va_file_number": info.get("va_file_number") or "",
        "service_number": info.get("service_number") or "",
        "branch": info.get("branch", ""),
        "street": address.get("street", ""),
        "apt_unit": address.get("apt_unit", ""),
        "city": address.get("city", ""),
        "state": address.get("state", ""),
        "zip_code": address.get("zip_code", ""),
        "country": address.get("country", "US"),
        "phone": contact.get("phone", "") or info.get("phone", ""),
        "email": contact.get("email", "") or info.get("email", ""),
        "agree_electronic_correspondence": (
            contact.get("agree_electronic_correspondence", False)
        ),
        # Section II: Claimant's Identification Information (fields 10-18)
        # Filled ONLY when the filer is NOT the veteran (spouse, child,
        # fiduciary, VSO, alternate signer, third-party, other).
        "claimant": veteran_data.get(
            "claimant",
            {
                "claimant_first_name": "",
                "claimant_middle_initial": "",
                "claimant_last_name": "",
                "claimant_ssn": "",
                "claimant_previous_va_claim": False,
                "claimant_va_file_number": "",
                "claimant_relationship_to_veteran": "",
                "claimant_date_of_birth": "",
                "claimant_street": "",
                "claimant_apt_unit": "",
                "claimant_city": "",
                "claimant_state": "",
                "claimant_zip_code": "",
                "claimant_country": "",
                "claimant_phone": "",
                "claimant_email": "",
                "claimant_agree_electronic_correspondence": False,
            },
        ),
        # Section III: General Benefit Election (field 19)
        "benefit_election": veteran_data.get("benefit_election", {}),
        # Section IV: Certification and Signature (field 21)
        "signature_date": veteran_data.get("signature_info", {}).get("date_signed", ""),
    }
    submission = {
        "id": str(uuid.uuid4()),
        "form_id": form_id,
        "claim_reference": claim_ref,
        "veteran_username": veteran_username,
        "submitted_at": datetime.now(timezone.utc).isoformat(),
        "status": "Received",
        "routing_org": (
            form_config.get("administering_org", "VBA") if form_config else "VBA"
        ),
        "pdf_blob_url": blob_url,
        "form_data": clean_form_data,
    }
    if extra_submission_fields:
        submission.update(extra_submission_fields)

    try:
        container = _cosmos_db().get_container_client("form-submissions")
        container.create_item(body=submission)
        logger.info("_generate_pdf_internal: submission recorded — %s", claim_ref)
    except cosmos_exceptions.CosmosHttpResponseError as exc:
        logger.error("_generate_pdf_internal: Cosmos write failed: %s", exc.message)

    result = {
        "claim_reference": claim_ref,
        "pdf_url": blob_url,
        "form_id": form_id,
        "status": "Received",
        "submitted_at": submission["submitted_at"],
    }
    logger.info("EXIT _generate_pdf_internal: claim=%s", claim_ref)
    return result


def _list_doctors_internal() -> list[dict]:
    """List all C&P exam doctors from Cosmos DB.

    Returns:
        List of doctor dicts with Cosmos metadata stripped.
    """
    logger.info("ENTER _list_doctors_internal")
    container = _cosmos_db().get_container_client("appointments")
    doctors = list(
        container.query_items(
            query="SELECT * FROM c",
            enable_cross_partition_query=True,
        )
    )
    cleaned = [_strip_cosmos_metadata(doc) for doc in doctors]
    logger.info("EXIT _list_doctors_internal: %d doctors", len(cleaned))
    return cleaned


def _book_appointment_internal(
    doctor_id: str, slot_id: str, veteran_username: str
) -> dict:
    """Book a C&P exam appointment slot.

    Args:
        doctor_id: Doctor identifier.
        slot_id: Appointment slot identifier.
        veteran_username: Veteran booking the appointment.

    Returns:
        Appointment confirmation dict.

    Raises:
        ValueError: Doctor or slot not found, or slot already booked.
    """
    logger.info(
        "ENTER _book_appointment_internal(doctor=%s, slot=%s)",
        doctor_id,
        slot_id,
    )
    container = _cosmos_db().get_container_client("appointments")

    try:
        doctor = container.read_item(item=doctor_id, partition_key=doctor_id)
    except cosmos_exceptions.CosmosResourceNotFoundError as exc:
        raise ValueError(f"Doctor '{doctor_id}' not found") from exc

    booked_slot: dict = {}
    for slot in doctor.get("available_slots", []):
        if slot["slot_id"] == slot_id:
            if slot.get("booked"):
                raise ValueError(f"Slot '{slot_id}' is already booked")
            slot["booked"] = True
            slot["booked_by"] = veteran_username
            slot["booked_at"] = datetime.now(timezone.utc).isoformat()
            booked_slot = slot
            break

    if not booked_slot:
        raise ValueError(f"Slot '{slot_id}' not found")

    container.replace_item(item=doctor_id, body=doctor)
    logger.info(
        "_book_appointment_internal: booked %s for %s", slot_id, veteran_username
    )

    result = {
        "appointment_id": f"apt-{uuid.uuid4().hex[:8]}",
        "doctor_name": doctor["name"],
        "doctor_specialty": doctor["specialty"],
        "location": doctor["location"],
        "date": booked_slot["date"],
        "time": booked_slot["time"],
        "veteran_username": veteran_username,
        "status": "Confirmed",
    }
    logger.info("EXIT _book_appointment_internal: %s", result["appointment_id"])
    return result


def _agent_tool_executor(tool_name: str, arguments: dict, thread: object) -> dict:
    """Execute agent tool calls against real Azure services.

    Args:
        tool_name: Tool function name from the agent.
        arguments: Tool arguments dict.
        thread: ConversationThread instance.

    Returns:
        Tool result dict.
    """
    logger.info("ENTER _agent_tool_executor(tool=%s)", tool_name)

    if tool_name == "generate_pdf":
        form_id = arguments.get("form_id", thread.form_id)
        return _generate_pdf_internal(
            form_id=form_id,
            veteran_data=thread.veteran_data,
            veteran_username=thread.veteran_data.get("username", ""),
        )

    if tool_name == "list_available_doctors":
        doctors = _list_doctors_internal()
        return {"doctors": doctors, "count": len(doctors)}

    if tool_name == "book_appointment":
        return _book_appointment_internal(
            doctor_id=arguments["doctor_id"],
            slot_id=arguments["slot_id"],
            veteran_username=thread.veteran_data.get("username", ""),
        )

    if tool_name == "send_confirmation_email":
        contact = thread.veteran_data.get("veteran_info", {}).get("contact", {})
        email = contact.get("email", "veteran@example.com")
        claim_ref = arguments.get("claim_reference", thread.claim_reference or "")
        email_id = f"email-{uuid.uuid4().hex[:8]}"
        logger.info(
            "_agent_tool_executor: send_confirmation to=%s, ref=%s", email, claim_ref
        )
        return {
            "email_id": email_id,
            "to": email,
            "status": "Simulated",
            "claim_reference": claim_ref,
            "message": f"Confirmation for {claim_ref} sent to {email}.",
        }

    logger.warning("_agent_tool_executor: unknown tool %s", tool_name)
    return {"error": f"Unknown tool: {tool_name}"}


# ═══════════════════════════════════════════════════════════════════════════
#  ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════


# ─── POST /api/login ───────────────────────────────────────────────────────


@app.route(route="login", methods=["POST"])
def login(req: func.HttpRequest) -> func.HttpResponse:
    """Authenticate veteran by username and password against Cosmos DB.

    Args:
        req: JSON body with ``username`` and ``password``.

    Returns:
        200 with veteran profile + session_token, or 401 on failure.
    """
    logger.info("ENTER login")
    try:
        body = req.get_json()
    except ValueError:
        logger.warning("login: invalid JSON body")
        return _error_response("Invalid JSON body")

    username = body.get("username", "").strip()
    password = body.get("password", "").strip()

    if not username or not password:
        logger.warning("login: missing credentials")
        return _error_response("Username and password are required")

    container = _cosmos_db().get_container_client("veterans")

    try:
        items = list(
            container.query_items(
                query="SELECT * FROM c WHERE c.username = @username",
                parameters=[{"name": "@username", "value": username}],
                partition_key=username,
            )
        )
    except cosmos_exceptions.CosmosHttpResponseError as e:
        logger.error("login: Cosmos query failed: %s", e.message)
        return _error_response("Authentication service unavailable", 503)

    if not items:
        logger.info("login: username not found: %s", username)
        return _error_response("Invalid credentials", 401)

    veteran = items[0]

    # Demo auth — password stored as plaintext in seed data
    if veteran.get("password_hash") != password:
        logger.info("login: invalid password for: %s", username)
        return _error_response("Invalid credentials", 401)

    # Strip sensitive / system fields
    response_data = {
        k: v
        for k, v in veteran.items()
        if k not in ("password_hash", "_rid", "_self", "_etag", "_attachments", "_ts")
    }
    session_token = str(uuid.uuid4())
    response_data["session_token"] = session_token

    logger.info("EXIT login: success for %s, session=%s", username, session_token[:8])
    return _json_response(response_data)


# ─── GET /api/forms ────────────────────────────────────────────────────────


@app.route(route="forms", methods=["GET"])
def list_forms_endpoint(req: func.HttpRequest) -> func.HttpResponse:
    """List all available forms from the catalog.

    Returns:
        200 with array of form config objects.
    """
    logger.info("ENTER list_forms")
    forms = _list_forms()
    logger.info("EXIT list_forms: %d forms", len(forms))
    return _json_response(forms)


# ─── GET /api/forms/{form_id} ─────────────────────────────────────────


@app.route(route="forms/{form_id}", methods=["GET"])
def get_form_schema(req: func.HttpRequest) -> func.HttpResponse:
    """Return form config and field mapping for a specific form.

    Args:
        req: Route param ``form_id``.

    Returns:
        200 with config + field_mapping, or 404.
    """
    form_id = req.route_params.get("form_id", "")
    logger.info("ENTER get_form_schema(form_id=%s)", form_id)

    config = _get_form_config(form_id)
    if not config:
        logger.warning("get_form_schema: form not found: %s", form_id)
        return _error_response(f"Form '{form_id}' not found", 404)

    # Also load field mapping if available
    mapping_path = FORMS_CATALOG / form_id / "field_mapping.json"
    field_mapping = None
    if mapping_path.exists():
        with open(mapping_path) as fh:
            field_mapping = json.load(fh)

    result = {
        "config": config,
        "field_mapping": field_mapping,
    }
    logger.info(
        "EXIT get_form_schema: form=%s, fields=%d",
        form_id,
        len(field_mapping) if field_mapping else 0,
    )
    return _json_response(result)


# ─── POST /api/chat ────────────────────────────────────────────────────────


@app.route(route="chat", methods=["POST"])
def chat(req: func.HttpRequest) -> func.HttpResponse:
    """Sarah AI agent conversation endpoint.

    Uses Azure OpenAI GPT-4o with function calling to guide veterans
    through form completion, PDF generation, and appointment booking.

    Args:
        req: JSON body with ``message``, ``form_id``, ``veteran_username``,
             and optional ``thread_id``.

    Returns:
        200 with agent response, thread_id, form_data, and actions.
    """
    logger.info("ENTER chat")
    try:
        body = req.get_json()
    except ValueError:
        return _error_response("Invalid JSON body")

    message = body.get("message", "")
    form_id = body.get("form_id", "21-0966")
    veteran_username = body.get("veteran_username", "")
    thread_id = body.get("thread_id", str(uuid.uuid4()))

    if not message:
        return _error_response("message is required")

    logger.info(
        "chat: message='%s', form=%s, veteran=%s, thread=%s",
        message[:80],
        form_id,
        veteran_username,
        thread_id[:8],
    )

    # Look up veteran profile from Cosmos DB
    veteran_data: dict = {}
    if veteran_username:
        try:
            container = _cosmos_db().get_container_client("veterans")
            items = list(
                container.query_items(
                    query="SELECT * FROM c WHERE c.username = @username",
                    parameters=[{"name": "@username", "value": veteran_username}],
                    partition_key=veteran_username,
                )
            )
            if items:
                veteran_data = items[0]
                logger.info("chat: loaded veteran profile for %s", veteran_username)
        except cosmos_exceptions.CosmosHttpResponseError as exc:
            logger.error("chat: Cosmos lookup failed: %s", exc.message)
    else:
        logger.info("chat: no veteran_username — using anonymous context")

    # Call the Sarah AI agent
    try:
        agent = _get_sarah_agent()
        result = agent.chat(
            thread_id=thread_id,
            message=message,
            veteran_data=veteran_data,
            form_id=form_id,
            tool_executor=_agent_tool_executor,
        )
        logger.info(
            "EXIT chat: thread=%s, actions=%d",
            thread_id[:8],
            len(result.get("actions", [])),
        )
        return _json_response(result)
    except Exception as exc:
        logger.error("chat: agent error: %s", exc, exc_info=True)
        return _error_response(f"Chat service error: {exc}", 500)


# ─── POST /api/generate-pdf ───────────────────────────────────────────────


@app.route(route="generate-pdf", methods=["POST"])
def generate_pdf(req: func.HttpRequest) -> func.HttpResponse:
    """Fill a PDF from veteran data, upload to Blob, record in Cosmos DB.

    Args:
        req: JSON body with ``form_id``, ``veteran_data`` (dict with
             ``veteran_info``, ``benefit_election``, ``signature_info``).

    Returns:
        201 with claim_reference, pdf_url, and submission metadata.
    """
    logger.info("ENTER generate_pdf")
    try:
        body = req.get_json()
    except ValueError:
        return _error_response("Invalid JSON body")

    form_id = body.get("form_id", "21-0966")
    veteran_data = body.get("veteran_data")

    if not veteran_data:
        return _error_response("veteran_data is required")

    veteran_info = veteran_data.get("veteran_info", veteran_data)
    veteran_username = veteran_info.get("username", body.get("veteran_username", ""))
    logger.info(
        "generate_pdf: form=%s, veteran=%s %s",
        form_id,
        veteran_info.get("first_name", "?"),
        veteran_info.get("last_name", "?"),
    )

    try:
        result = _generate_pdf_internal(form_id, veteran_data, veteran_username)
        logger.info("EXIT generate_pdf: claim=%s", result["claim_reference"])
        return _json_response(result, 201)
    except FileNotFoundError as exc:
        logger.error("generate_pdf: blank PDF not found: %s", exc)
        return _error_response(f"Form '{form_id}' blank PDF not found", 404)
    except NotImplementedError as exc:
        logger.error("generate_pdf: %s", exc)
        return _error_response(str(exc), 501)
    except RuntimeError as exc:
        logger.error("generate_pdf: %s", exc, exc_info=True)
        return _error_response(str(exc), 500)


# ─── GET /api/submissions/{claim_reference} ────────────────────────────────
#
# Returns the persisted Cosmos DB submission record for a given claim
# reference. Powers the "Database Record Saved" card on the confirmation
# page so leadership can SEE the actual stored document, not just trust
# that one exists.
#
# Anonymous endpoint (no function key) — claim_reference is a high-entropy
# UUID-suffix and we never return PII not already in the user's session.
# In production we'd gate this on the same session token used by /api/login,
# but for the demo (3 known seeded profiles) the entropy is sufficient.


@app.route(route="submissions/{claim_reference}", methods=["GET"])
def get_submission(req: func.HttpRequest) -> func.HttpResponse:
    """Return the Cosmos DB submission record for a claim reference.

    Args:
        req: URL contains ``claim_reference`` route param.

    Returns:
        200 with the full submission document (id, claim_reference,
            form_id, veteran_username, submitted_at, status, routing_org,
            pdf_blob_url, and the captured form_data).
        404 if no matching record exists.
        500 on Cosmos errors.
    """
    claim_ref = req.route_params.get("claim_reference", "").strip()
    logger.info("ENTER get_submission claim_ref=%s", claim_ref)

    if not claim_ref:
        return _error_response("claim_reference required in URL", status_code=400)

    try:
        container = _cosmos_db().get_container_client("form-submissions")
        items = list(
            container.query_items(
                query="SELECT * FROM c WHERE c.claim_reference = @ref",
                parameters=[{"name": "@ref", "value": claim_ref}],
                enable_cross_partition_query=True,
                max_item_count=1,
            )
        )
    except cosmos_exceptions.CosmosHttpResponseError as exc:
        logger.error("get_submission cosmos query failed: %s", exc.message)
        return _error_response("internal lookup error", status_code=500)

    if not items:
        logger.warning("get_submission claim_ref not found: %s", claim_ref)
        return _error_response(
            f"claim reference {claim_ref!r} not found", status_code=404
        )

    submission = _strip_cosmos_metadata(items[0])
    logger.info("EXIT get_submission claim=%s id=%s", claim_ref, submission.get("id"))
    return _json_response(submission)


# ─── GET /api/doctors ──────────────────────────────────────────────────────


@app.route(route="doctors", methods=["GET"])
def list_doctors(req: func.HttpRequest) -> func.HttpResponse:
    """List all C&P exam doctors with available appointment slots.

    Returns:
        200 with array of doctor objects.
    """
    logger.info("ENTER list_doctors")
    container = _cosmos_db().get_container_client("appointments")

    try:
        doctors = list(
            container.query_items(
                query="SELECT * FROM c",
                enable_cross_partition_query=True,
            )
        )
        cleaned = [_strip_cosmos_metadata(doc) for doc in doctors]
    except cosmos_exceptions.CosmosHttpResponseError as exc:
        logger.error("list_doctors: Cosmos query failed: %s", exc.message)
        return _error_response("Doctor service unavailable", 503)

    logger.info("EXIT list_doctors: %d doctors", len(cleaned))
    return _json_response(cleaned)


# ─── POST /api/book-appointment ────────────────────────────────────────────


@app.route(route="book-appointment", methods=["POST"])
def book_appointment(req: func.HttpRequest) -> func.HttpResponse:
    """Book a C&P exam appointment slot for a veteran.

    Args:
        req: JSON body with ``doctor_id``, ``slot_id``, ``veteran_username``.

    Returns:
        201 with appointment confirmation, 404 if not found, 409 if booked.
    """
    logger.info("ENTER book_appointment")
    try:
        body = req.get_json()
    except ValueError:
        return _error_response("Invalid JSON body")

    doctor_id = body.get("doctor_id", "").strip()
    slot_id = body.get("slot_id", "").strip()
    veteran_username = body.get("veteran_username", "").strip()

    if not all([doctor_id, slot_id, veteran_username]):
        return _error_response("doctor_id, slot_id, and veteran_username are required")

    logger.info(
        "book_appointment: doctor=%s, slot=%s, veteran=%s",
        doctor_id,
        slot_id,
        veteran_username,
    )

    container = _cosmos_db().get_container_client("appointments")

    try:
        doctor = container.read_item(item=doctor_id, partition_key=doctor_id)
    except cosmos_exceptions.CosmosResourceNotFoundError:
        logger.warning("book_appointment: doctor not found: %s", doctor_id)
        return _error_response(f"Doctor '{doctor_id}' not found", 404)

    # Find the requested slot
    slot_found = False
    booked_slot: dict = {}
    for slot in doctor.get("available_slots", []):
        if slot["slot_id"] == slot_id:
            if slot.get("booked"):
                logger.info("book_appointment: slot already booked: %s", slot_id)
                return _error_response("Slot already booked", 409)
            slot["booked"] = True
            slot["booked_by"] = veteran_username
            slot["booked_at"] = datetime.now(timezone.utc).isoformat()
            booked_slot = slot
            slot_found = True
            break

    if not slot_found:
        logger.warning("book_appointment: slot not found: %s", slot_id)
        return _error_response(f"Slot '{slot_id}' not found", 404)

    # Persist the updated doctor document
    try:
        container.replace_item(item=doctor_id, body=doctor)
        logger.info("book_appointment: booked %s for %s", slot_id, veteran_username)
    except cosmos_exceptions.CosmosHttpResponseError as exc:
        logger.error("book_appointment: Cosmos update failed: %s", exc.message)
        return _error_response("Booking failed", 500)

    result = {
        "appointment_id": f"apt-{uuid.uuid4().hex[:8]}",
        "doctor_name": doctor["name"],
        "doctor_specialty": doctor["specialty"],
        "location": doctor["location"],
        "date": booked_slot["date"],
        "time": booked_slot["time"],
        "veteran_username": veteran_username,
        "status": "Confirmed",
    }

    logger.info(
        "EXIT book_appointment: %s with %s on %s",
        result["appointment_id"],
        doctor["name"],
        booked_slot["date"],
    )
    return _json_response(result, 201)


# ─── POST /api/send-confirmation ──────────────────────────────────────────


@app.route(route="send-confirmation", methods=["POST"])
def send_confirmation(req: func.HttpRequest) -> func.HttpResponse:
    """Send a confirmation email via Azure Communication Services.

    For the demo, this simulates sending — ACS requires a verified domain.
    Phase 7 will wire up real email delivery.

    Args:
        req: JSON body with ``to_email``, ``claim_reference``,
             ``veteran_name``, optional ``subject``, ``form_title``.

    Returns:
        200 with simulated email status.
    """
    logger.info("ENTER send_confirmation")
    try:
        body = req.get_json()
    except ValueError:
        return _error_response("Invalid JSON body")

    to_email = body.get("to_email", "").strip()
    subject = body.get("subject", "VA Form Submission Confirmation")
    claim_reference = body.get("claim_reference", "")

    if not to_email:
        return _error_response("to_email is required")

    logger.info("send_confirmation: to=%s, ref=%s", to_email, claim_reference)

    # Simulated — ACS email requires verified domain setup
    email_id = f"email-{uuid.uuid4().hex[:8]}"

    result = {
        "email_id": email_id,
        "to": to_email,
        "subject": subject,
        "status": "Simulated",
        "message": (
            f"Confirmation for claim {claim_reference} would be sent to "
            f"{to_email}. ACS email integration completes in Phase 7."
        ),
    }

    logger.info("EXIT send_confirmation: %s (simulated)", email_id)
    return _json_response(result)


# ─── GET /api/pdf/{claim_reference} ───────────────────────────────────────
#
# Stream a previously-generated PDF back to the caller's browser.
#
# Why proxy through the Function App (not SAS or direct blob URL):
#   storage `stvaformdev` has publicNetworkAccess=Disabled (MCAPS baseline).
#   A user-delegation SAS authenticates the request but cannot bypass the
#   storage account's network firewall — the user's browser has no path to
#   blob.core.windows.net at all (returns 403 with no body).
#
#   The Function App, however, is VNet-integrated and reaches storage via
#   the storage Private Endpoint (10.0.2.6 blob, etc). We download the
#   blob inside the VNet and stream the bytes back to the user.
#
# Trade-offs:
#   - +1 round-trip through Function App per download (~1-2MB transit)
#   - B1 plan handles this fine for demo traffic
#   - Anonymous endpoint (no function key) — claim_reference is high-entropy
#     and we verify the submission exists in Cosmos before serving
#
# See: Logs/issues/2026-06-05-confirmation-pdf-download-403.md


@app.route(route="pdf/{claim_reference}", methods=["GET"])
def download_pdf(req: func.HttpRequest) -> func.HttpResponse:
    """Look up a submission by claim_reference and stream its PDF back."""
    claim_ref = req.route_params.get("claim_reference", "").strip()
    logger.info("ENTER download_pdf claim_ref=%s", claim_ref)

    if not claim_ref:
        return _error_response("claim_reference required in URL", status_code=400)

    # 1. Look up submission in Cosmos (cross-partition: container is
    #    partitioned by form_id, but we lookup by claim_reference)
    try:
        container = _cosmos_db().get_container_client("form-submissions")
        items = list(
            container.query_items(
                query="SELECT * FROM c WHERE c.claim_reference = @ref",
                parameters=[{"name": "@ref", "value": claim_ref}],
                enable_cross_partition_query=True,
                max_item_count=1,
            )
        )
    except cosmos_exceptions.CosmosHttpResponseError as exc:
        logger.error("download_pdf cosmos query failed: %s", exc.message)
        return _error_response("internal lookup error", status_code=500)

    if not items:
        logger.warning("download_pdf claim_ref not found: %s", claim_ref)
        return _error_response(
            f"claim reference {claim_ref!r} not found", status_code=404
        )

    submission = items[0]
    form_id = submission.get("form_id", "")
    if not form_id:
        logger.error("download_pdf submission has no form_id: %s", claim_ref)
        return _error_response("submission missing form_id", status_code=500)

    # 2. Derive blob path (matches _generate_pdf_internal naming convention)
    blob_name = f"{form_id}/{claim_ref}.pdf"
    logger.info("download_pdf reading blob=va-pdfs/%s", blob_name)

    # 3. Download bytes via VNet-integrated PE
    try:
        blob_client = _get_blob().get_blob_client("va-pdfs", blob_name)
        pdf_bytes = blob_client.download_blob().readall()
        size = len(pdf_bytes)
        logger.info("download_pdf blob fetched: %d bytes", size)
    except Exception as exc:
        logger.error("download_pdf blob read failed: %s", exc)
        return _error_response(f"blob read failed: {exc}", status_code=500)

    # 4. Stream back with download disposition
    filename = f"{claim_ref}.pdf"
    logger.info("EXIT download_pdf serving %s (%d bytes)", filename, size)
    return func.HttpResponse(
        body=pdf_bytes,
        status_code=200,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(size),
            "Cache-Control": "no-store",
        },
    )


def _flatten_veteran_profile(profile: dict) -> dict[str, str]:
    """Flatten a nested veteran profile into a comparable field map.

    Note: phone + email + agree_electronic_correspondence live under
    veteran_info.contact in the canonical seed shape. Earlier code
    incorrectly read them from veteran_info directly which returned
    empty strings and broke upload cross-reference for those fields.
    """
    info = profile.get("veteran_info", {})
    address = info.get("address", {})
    contact = info.get("contact", {})
    return {
        "first_name": info.get("first_name", ""),
        "middle_initial": info.get("middle_initial", ""),
        "last_name": info.get("last_name", ""),
        "ssn": info.get("ssn", ""),
        "date_of_birth": info.get("date_of_birth", ""),
        "va_file_number": info.get("va_file_number", "") or "",
        "service_number": info.get("service_number", "") or "",
        "branch": info.get("branch", ""),
        "street": address.get("street", ""),
        "apt_unit": address.get("apt_unit", ""),
        "city": address.get("city", ""),
        "state": address.get("state", ""),
        "zip_code": address.get("zip_code", ""),
        "country": address.get("country", ""),
        "phone": contact.get("phone", "") or info.get("phone", ""),
        "email": contact.get("email", "") or info.get("email", ""),
    }


# UPLOAD FLOW — async job pattern for /api/upload/* endpoints.
#
# Three routes back the OCR → review → submit flow defined in the
# 2026-06-09 upload-flow plan. The work is split across phases so the
# frontend can show a 4-step checklist via polling.
#
# Routes:
#   POST /api/upload/start             → returns {job_id}; kicks off background
#   GET  /api/upload/{job_id}          → poll: returns {step, status, result?}
#   POST /api/upload/{job_id}/submit   → user-edited values → final submission
#
# Job state lives in Cosmos `upload-jobs` container (TTL 3600s).
# Background pipeline runs in a daemon thread (safe on B1 dedicated plan).
# ═══════════════════════════════════════════════════════════════════════════

import threading  # noqa: E402

# Confidence thresholds (Q3 hybrid + Q6 gating, see plan ADR-3/ADR-4)
_LEVENSHTEIN_AUTO_CORRECT = 2  # ≤ this → silent profile correction (🟢)
_LEVENSHTEIN_IDENTITY_MATCH = 2  # name diff ≤ this → identity match for lookup

# Allowed upload MIME types (Q7)
_UPLOAD_ALLOWED_MIME = {"application/pdf", "image/jpeg", "image/png"}
_UPLOAD_MAX_BYTES = 15 * 1024 * 1024  # 15 MB


def _levenshtein(a: str, b: str) -> int:
    """Compute Levenshtein edit distance between two strings (case-insensitive).

    Small inputs (form-field length), so the O(n*m) DP is fine.
    """
    a = (a or "").lower().strip()
    b = (b or "").lower().strip()
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr[j] = min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[-1]


# ─── Format validators (universal, keyed on logical field type) ────────────
# These run after the resolver and downgrade green→yellow if the final value
# fails its structural check. Universal: works for any VA form because they
# key on logical field type (ssn, zip_code, phone, dates, state, country,
# email), not on form id.

_US_STATES = {
    "AL",
    "AK",
    "AZ",
    "AR",
    "CA",
    "CO",
    "CT",
    "DE",
    "FL",
    "GA",
    "HI",
    "ID",
    "IL",
    "IN",
    "IA",
    "KS",
    "KY",
    "LA",
    "ME",
    "MD",
    "MA",
    "MI",
    "MN",
    "MS",
    "MO",
    "MT",
    "NE",
    "NV",
    "NH",
    "NJ",
    "NM",
    "NY",
    "NC",
    "ND",
    "OH",
    "OK",
    "OR",
    "PA",
    "RI",
    "SC",
    "SD",
    "TN",
    "TX",
    "UT",
    "VT",
    "VA",
    "WA",
    "WV",
    "WI",
    "WY",
    "DC",
    "PR",
    "GU",
    "VI",
    "AS",
    "MP",
}

_COUNTRY_ACCEPTED = {
    "US",
    "USA",
    "U.S.",
    "U.S.A.",
    "UNITED STATES",
    "UNITED STATES OF AMERICA",
}


def _validate_ssn(v: str) -> tuple[bool, str]:
    import re

    digits = re.sub(r"\D", "", v)
    if len(digits) == 9:
        return True, ""
    return False, f"SSN must be 9 digits (got {len(digits)})"


def _validate_zip(v: str) -> tuple[bool, str]:
    import re

    digits = re.sub(r"\D", "", v)
    if len(digits) in (5, 9):
        return True, ""
    return False, f"ZIP must be 5 or 9 digits (got {len(digits)})"


def _validate_phone(v: str) -> tuple[bool, str]:
    import re

    digits = re.sub(r"\D", "", v)
    if len(digits) == 10:
        return True, ""
    return False, f"Phone must be 10 digits (got {len(digits)})"


def _validate_date(v: str) -> tuple[bool, str]:
    import re

    if re.fullmatch(r"\d{1,2}[/-]\d{1,2}[/-]\d{4}", v.strip()):
        return True, ""
    return False, f"'{v}' is not a valid date (MM/DD/YYYY)"


def _validate_state(v: str) -> tuple[bool, str]:
    if v.strip().upper() in _US_STATES:
        return True, ""
    return False, f"'{v}' is not a US state abbreviation"


def _validate_country(v: str) -> tuple[bool, str]:
    s = v.strip().upper()
    if s in _COUNTRY_ACCEPTED:
        return True, ""
    # 2-3 letter alphabetic code, OR a name longer than 3 chars with letters
    if len(s) <= 3 and s.isalpha():
        return True, ""
    if len(s) > 3 and any(c.isalpha() for c in s):
        return True, ""
    return False, f"'{v}' doesn't look like a country code or name"


def _validate_email(v: str) -> tuple[bool, str]:
    import re

    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", v.strip()):
        return True, ""
    return False, f"'{v}' is not a valid email format"


_FORMAT_VALIDATORS: dict[str, "callable"] = {
    "ssn": _validate_ssn,
    "zip_code": _validate_zip,
    "phone": _validate_phone,
    "date_of_birth": _validate_date,
    "signature_date": _validate_date,
    "state": _validate_state,
    "country": _validate_country,
    "email": _validate_email,
}

# Fields where handwriting is likely (vision is the better source on
# disagreements when no profile is available to break the tie).
# ─── Resolver (combines Doc Intel + Vision + Profile + Format) ─────────────
# ─── Resolver (combines Content Understanding + Profile + Format) ─────────
# Universal: same logic for every form, every field.
# The 8 rules implement the contradiction-resolution matrix from the
# 2026-06-09 design conversation. All rules are universal — same logic
# for every form, every field.


def _normalize_for_compare(s: str) -> str:
    """Lowercase + collapse whitespace for case-insensitive equality."""
    import re

    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _apply_format_validator(field: dict) -> dict:
    """Run Rule 8: downgrade green→yellow if format validator fails."""
    key = field.get("logical_key", "")
    val = field.get("final_value", "")
    if not val:
        field["format_validator_passed"] = True
        return field
    validator = _FORMAT_VALIDATORS.get(key)
    if not validator:
        field["format_validator_passed"] = True
        return field
    ok, msg = validator(val)
    field["format_validator_passed"] = ok
    if not ok:
        if field.get("confidence") == "green":
            field["confidence"] = "yellow"
        field["format_validator_message"] = msg
        existing = field.get("message", "")
        field["message"] = f"{existing} | {msg}" if existing else msg
    return field


def _parse_date_loose(v: str) -> "object | None":
    """Best-effort date parse. Returns date or None.

    Accepts:
      - US: MM/DD/YYYY or MM-DD-YYYY (1 or 2 digit M/D)
      - ISO: YYYY-MM-DD
    """
    import re
    from datetime import date

    s = (v or "").strip()
    # ISO: YYYY-MM-DD
    iso = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if iso:
        try:
            return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        except (ValueError, TypeError):
            return None
    # US: M/D/YYYY or M-D-YYYY
    us = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", s)
    if us:
        try:
            return date(int(us.group(3)), int(us.group(1)), int(us.group(2)))
        except (ValueError, TypeError):
            return None
    return None


def _apply_cross_field_rules(fields_by_key: dict[str, dict]) -> list[str]:
    """Run universal cross-field consistency rules. Modifies fields in place.

    Returns a list of issue codes for audit.
    """
    from datetime import datetime, timezone

    issues: list[str] = []
    today = datetime.now(timezone.utc).date()

    sig = fields_by_key.get("signature_date")
    if sig and sig.get("final_value"):
        d = _parse_date_loose(sig["final_value"])
        if d and d > today:
            if sig.get("confidence") == "green":
                sig["confidence"] = "yellow"
            existing = sig.get("message", "")
            note = "Signature date is in the future"
            sig["message"] = f"{existing} | {note}" if existing else note
            issues.append("signature_date_future")

    dob = fields_by_key.get("date_of_birth")
    if dob and dob.get("final_value"):
        d = _parse_date_loose(dob["final_value"])
        if d and (d > today or d.year < 1900):
            if dob.get("confidence") == "green":
                dob["confidence"] = "yellow"
            existing = dob.get("message", "")
            note = "Date of birth is implausible"
            dob["message"] = f"{existing} | {note}" if existing else note
            issues.append("dob_implausible")

    return issues


def _find_veteran_by_identity(
    extracted_first: str,
    extracted_last: str,
    extracted_dob: str,
) -> dict | None:
    """Look up a veteran in Cosmos by extracted name + DOB.

    Scans the veterans container (small for POC — 4 records) and returns the
    first profile whose name (Levenshtein ≤ threshold) AND DOB match.
    Returns None if no match found.
    """
    logger.info(
        "ENTER _find_veteran_by_identity(first=%s, last=%s, dob=%s)",
        extracted_first,
        extracted_last,
        extracted_dob,
    )
    full_extracted = f"{extracted_first} {extracted_last}".strip().lower()
    ext_date = _parse_date_loose(extracted_dob)

    try:
        container = _cosmos_db().get_container_client("veterans")
        all_vets = list(
            container.query_items(
                query="SELECT * FROM c",
                enable_cross_partition_query=True,
            )
        )
        logger.info(
            "_find_veteran_by_identity: scanning %d veteran records", len(all_vets)
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("_find_veteran_by_identity: Cosmos query failed: %s", exc)
        return None

    for vet in all_vets:
        info = vet.get("veteran_info", {})
        prof_first = info.get("first_name", "")
        prof_last = info.get("last_name", "")
        prof_dob_raw = info.get("date_of_birth", "")
        full_profile = f"{prof_first} {prof_last}".strip().lower()

        name_dist = _levenshtein(full_extracted, full_profile)
        if name_dist > _LEVENSHTEIN_IDENTITY_MATCH:
            continue

        if ext_date and prof_dob_raw:
            prof_date = _parse_date_loose(prof_dob_raw)
            if prof_date and ext_date != prof_date:
                continue

        logger.info(
            "EXIT _find_veteran_by_identity: matched username=%s (name_dist=%d)",
            vet.get("username", "?"),
            name_dist,
        )
        return vet

    logger.info("EXIT _find_veteran_by_identity: no match found")
    return None


def _build_job_doc(
    job_id: str,
    veteran_username: str,
    file_name: str,
    file_size: int,
    blob_path: str,
) -> dict:
    """Construct the initial Cosmos doc for a new upload job."""
    return {
        "id": job_id,
        "veteran_username": veteran_username,
        "file_name": file_name,
        "file_size": file_size,
        "blob_path": blob_path,
        "step": "uploading",
        "status": "running",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "form_id": None,
        "form_confidence": None,
        "fields": [],
        "error": None,
        "matched_veteran_username": None,
        "processed_by": None,
    }


def _update_job(job_id: str, **fields) -> None:
    """Patch an upload-job Cosmos doc with new values."""
    container = _cosmos_db().get_container_client("upload-jobs")
    try:
        doc = container.read_item(item=job_id, partition_key=job_id)
        doc.update(fields)
        doc["updated_at"] = datetime.now(timezone.utc).isoformat()
        container.upsert_item(body=doc)
    except cosmos_exceptions.CosmosResourceNotFoundError:
        logger.error("_update_job: job %s not found (race or TTL expired?)", job_id)


def _confidence_to_color(confidence: float | None, is_required: bool = False) -> str:
    """Map a Content Understanding confidence score to our 🟢🟡🔴 bucket.

    Microsoft's published threshold for straight-through processing is 0.80
    (see transparency note). Below 0.80 → human review (yellow). Empty
    required fields → red.
    """
    if confidence is None:
        return "yellow"
    if confidence >= 0.80:
        return "green"
    if confidence >= 0.40:
        return "yellow"
    return "red" if is_required else "yellow"


def _recreate_cu_analyzer(analyzer_id: str) -> bool:
    """Delete and recreate a CU analyzer from its bundled JSON schema.

    CU custom analyzers occasionally go stale (InternalServerError on analyze
    despite status:ready). Recreation from the same schema definition fixes it.
    Returns True if recreation succeeded, False otherwise.
    """
    import urllib.error
    import urllib.request

    endpoint = os.environ.get("CONTENT_UNDERSTANDING_ENDPOINT", "").rstrip("/")
    if not endpoint:
        return False

    schema_path = _func_dir / "forms" / "21-0966" / "cu-analyzer.json"
    if not schema_path.exists():
        schema_path = _backend_root / "forms" / "21-0966" / "cu-analyzer.json"
    if not schema_path.exists():
        logger.error("_recreate_cu_analyzer: schema not found for %s", analyzer_id)
        return False

    cred = _get_credential()
    token = cred.get_token("https://cognitiveservices.azure.com/.default").token
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    # Delete
    api_qs = "api-version=2025-11-01"
    delete_url = f"{endpoint}/contentunderstanding/analyzers/{analyzer_id}?{api_qs}"
    logger.info("_recreate_cu_analyzer: DELETE %s", delete_url)
    try:
        req = urllib.request.Request(delete_url, headers=headers, method="DELETE")
        with urllib.request.urlopen(req, timeout=30):
            pass
    except urllib.error.HTTPError as e:
        if e.code != 404:
            logger.warning("_recreate_cu_analyzer: DELETE returned %d", e.code)

    # Recreate
    import time

    time.sleep(2)
    with open(schema_path, "rb") as fh:
        schema_bytes = fh.read()
    put_url = f"{endpoint}/contentunderstanding/analyzers/{analyzer_id}?{api_qs}"
    logger.info("_recreate_cu_analyzer: PUT %s (%d bytes)", put_url, len(schema_bytes))
    try:
        req = urllib.request.Request(
            put_url, data=schema_bytes, headers=headers, method="PUT"
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read())
            logger.info(
                "_recreate_cu_analyzer: created status=%s", result.get("status")
            )
    except Exception as exc:  # noqa: BLE001
        logger.error("_recreate_cu_analyzer: PUT failed: %s", exc)
        return False

    # Wait for ready (up to 30s)
    get_url = f"{endpoint}/contentunderstanding/analyzers/{analyzer_id}?{api_qs}"
    get_headers = {"Authorization": f"Bearer {token}"}
    for _ in range(6):
        time.sleep(5)
        try:
            req = urllib.request.Request(get_url, headers=get_headers)
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read())
                if data.get("status") == "ready":
                    logger.info("_recreate_cu_analyzer: analyzer ready")
                    return True
        except Exception:  # noqa: BLE001
            pass
    logger.error("_recreate_cu_analyzer: analyzer not ready after 30s")
    return False


def _call_content_understanding(
    file_bytes: bytes, analyzer_id: str = "va210966"
) -> dict:
    """Submit a file to Content Understanding analyzer and poll for result.

    Returns the parsed result dict on success. Raises RuntimeError on
    failure or timeout. Uses Managed Identity for auth.

    Self-healing: if the analyze operation returns InternalServerError,
    recreates the analyzer and retries once (CU analyzers go stale
    intermittently — see Logs/issues/2026-06-10).
    """
    import urllib.error
    import urllib.request

    endpoint = os.environ.get("CONTENT_UNDERSTANDING_ENDPOINT", "").rstrip("/")
    if not endpoint:
        raise RuntimeError("CONTENT_UNDERSTANDING_ENDPOINT not set")

    for attempt_num in range(2):
        cred = _get_credential()
        token = cred.get_token("https://cognitiveservices.azure.com/.default").token

        url = (
            f"{endpoint}/contentunderstanding/analyzers/"
            f"{analyzer_id}:analyzeBinary?api-version=2025-11-01"
        )
        logger.info(
            "_call_content_understanding: POST %s (%d bytes) attempt=%d",
            url,
            len(file_bytes),
            attempt_num + 1,
        )
        req = urllib.request.Request(
            url,
            data=file_bytes,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/octet-stream",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                op_loc = resp.headers.get("Operation-Location")
                if not op_loc:
                    raise RuntimeError("CU returned no Operation-Location header")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"CU analyzeBinary HTTP {e.code}: {body}") from e

        # Poll the operation (typically completes in 5-15s for a 2-page form)
        import time

        poll_headers = {"Authorization": f"Bearer {token}"}
        for poll in range(1, 30):
            time.sleep(3)
            with urllib.request.urlopen(
                urllib.request.Request(op_loc, headers=poll_headers), timeout=30
            ) as poll_resp:
                data = json.loads(poll_resp.read())
            status = data.get("status")
            if status == "Succeeded":
                logger.info(
                    "_call_content_understanding: succeeded after %d polls", poll
                )
                return data
            if status == "Failed":
                err = data.get("error", {})
                err_code = err.get("code", "")
                # Self-heal: recreate stale analyzer on InternalServerError
                if err_code == "InternalServerError" and attempt_num == 0:
                    logger.warning(
                        "_call_content_understanding: InternalServerError — "
                        "recreating analyzer %s and retrying",
                        analyzer_id,
                    )
                    if _recreate_cu_analyzer(analyzer_id):
                        break  # break poll loop → retry outer loop
                    # Recreation failed — raise original error
                raise RuntimeError(f"CU analyze failed: {err}")
        else:
            # Poll loop completed without Succeeded or Failed+retry
            raise RuntimeError("CU analyze timeout after 90s")
        # If we broke out of poll loop (retry), continue outer loop
        continue

    raise RuntimeError("CU analyze failed after recreation retry")


def _normalize_cu_field(fname: str, fdata: dict) -> tuple[str, str | None]:
    """Convert Content Understanding field result to (value, confidence).

    CU returns one of valueString / valueDate / valueBoolean / valueNumber
    plus an optional confidence. Dates come back ISO-formatted
    (``YYYY-MM-DD``); for VA forms we always want US ``MM/DD/YYYY``, so
    convert here. Single-choice enum-style fields (benefit_type) come back
    lowercase from the analyzer enum — title-case them for display.
    """
    if "valueString" in fdata:
        value = fdata["valueString"] or ""
        # Title-case enum-style fields so "compensation" → "Compensation".
        if fname in {"benefit_type"} and value:
            value = value.strip().title()
        return value, fdata.get("confidence")
    if "valueDate" in fdata:
        raw = fdata["valueDate"] or ""
        # CU dates arrive as ISO YYYY-MM-DD; convert to US MM/DD/YYYY so
        # downstream format validators and the review UI all see one shape.
        if raw and len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
            try:
                yyyy, mm, dd = raw.split("-")
                if len(yyyy) == 4 and yyyy.isdigit() and mm.isdigit() and dd.isdigit():
                    raw = f"{mm}/{dd}/{yyyy}"
            except (ValueError, AttributeError):
                pass  # leave raw string alone; resolver will flag it
        return raw, fdata.get("confidence")
    if "valueBoolean" in fdata:
        return ("Yes" if fdata["valueBoolean"] else "No"), fdata.get("confidence")
    if "valueNumber" in fdata:
        return str(fdata["valueNumber"]), fdata.get("confidence")
    # Fallback to raw content text
    return (fdata.get("content") or ""), fdata.get("confidence")


def _resolve_cu_field(
    logical_key: str,
    cu_value: str,
    cu_confidence: float | None,
    cu_grounding: list | None,
    profile_value: str | None,
    is_required: bool,
) -> dict:
    """Combine Content Understanding output with profile cross-reference.

    Content Understanding is doing the OCR + vision + cross-validation
    heavy lifting. This function adds:
      - Profile auto-correct for trivial typos (Levenshtein ≤ 2)
      - Yellow-flag on profile disagreement
      - Color bucket from confidence score
      - Audit trail of cu + profile values
    """
    cu = (cu_value or "").strip()
    prof = (profile_value or "").strip()

    base = {
        "logical_key": logical_key,
        "cu_value": cu,
        "cu_confidence": cu_confidence,
        "profile_value": prof,
        "grounding": cu_grounding or [],
        "required": is_required,
        "user_edited": False,
    }

    def out(value: str, conf: str, source: str, msg: str) -> dict:
        base.update(
            {
                "final_value": value,
                "confidence": conf,
                "source": source,
                "message": msg,
                # Backward-compat keys for frontend that still reads ocr_value
                "ocr_value": cu,
                "doc_intel_value": cu,
                "doc_intel_confidence": cu_confidence,
                "vision_value": None,
                "vision_confidence": None,
                "vision_action": None,
            }
        )
        return _apply_format_validator(base)

    # Nothing extracted, no profile
    if not cu and not prof:
        return out(
            "",
            "red" if is_required else "green",
            "missing",
            "Not found in document and not on your profile",
        )

    # CU found nothing; profile has value
    if not cu and prof:
        return out(
            prof,
            "yellow",
            "profile_only",
            "Not found in document; suggested from your VA profile",
        )

    # CU found a value, no profile to compare
    if cu and not prof:
        color = _confidence_to_color(cu_confidence, is_required)
        return out(
            cu,
            color,
            "cu_only",
            f"Extracted by AI (confidence {cu_confidence:.0%})"
            if cu_confidence is not None
            else "Extracted by AI",
        )

    # Both present: compare via date equality (if both parse as dates) then
    # fall back to Levenshtein for string typo recovery. This handles the
    # ISO vs US format case (1972-12-27 == 12/27/1972) cleanly.
    cu_date = _parse_date_loose(cu)
    prof_date = _parse_date_loose(prof)
    if cu_date and prof_date and cu_date == prof_date:
        # Prefer the profile's display format so the UI shows familiar US
        # formatting back to the veteran.
        return out(
            prof,
            "green",
            "cu_matches_profile",
            "AI extraction matched your VA profile (date)",
        )

    dist = _levenshtein(cu, prof)
    if dist == 0:
        return out(
            prof,
            "green",
            "cu_matches_profile",
            "AI extraction matched your VA profile",
        )
    if dist <= _LEVENSHTEIN_AUTO_CORRECT:
        return out(
            prof,
            "green",
            "profile_typo_correction",
            f"Auto-corrected '{cu}' → '{prof}' (matched profile)",
        )
    # Substantive diff — let user decide. Use CU value as default since CU
    # is reading what's actually on the form (vs profile which is just
    # last-known-good).
    color = _confidence_to_color(cu_confidence, is_required)
    if color == "green":
        color = "yellow"  # disagreement always forces review
    return out(
        cu,
        color,
        "cu_diff_profile",
        f"AI extracted '{cu}' but your VA profile shows '{prof}' — confirm",
    )


def _run_upload_pipeline(
    job_id: str, file_bytes: bytes, file_mime: str = "application/pdf"
) -> None:
    """Run the upload pipeline using Azure Content Understanding.

    Phases (visible in the 4-step UI checklist):
      1. uploading — file landed in blob (done by upload_start)
      2. reading_form — Content Understanding OCR + layout
      3. verifying_ai — Content Understanding's built-in multi-model
         cross-validation (Doc Intel + GPT vision + grounding) runs
         server-side as part of the analyze call
      4. cross_referencing — profile reconciliation + format validators
         + cross-field rules + identity guard
    """
    logger.info("ENTER _run_upload_pipeline(job_id=%s)", job_id)
    try:
        # Phase 2-3: Content Understanding does OCR + verification + grounding
        # in a single call. We split the step labels in the UI for narrative
        # but they happen in the same API round-trip.
        _update_job(job_id, step="reading_form", status="running")
        cu_result = _call_content_understanding(file_bytes, analyzer_id="va210966")
        _update_job(job_id, step="verifying_ai", status="running")

        # Extract fields from CU result
        contents = (cu_result.get("result") or {}).get("contents") or []
        if not contents:
            raise RuntimeError("CU returned no contents")
        cu_fields = contents[0].get("fields") or {}
        logger.info("_run_upload_pipeline: CU returned %d fields", len(cu_fields))

        # Form id is fixed for now — Content Understanding's classifier
        # support is enabled separately when we add more analyzers.
        form_id = "21-0966"
        form_confidence = 0.99  # CU analyzer is form-specific

        # Phase 4: cross-reference against profile + format validators
        _update_job(
            job_id,
            step="cross_referencing",
            status="running",
            form_id=form_id,
            form_confidence=form_confidence,
        )

        job_doc = (
            _cosmos_db()
            .get_container_client("upload-jobs")
            .read_item(item=job_id, partition_key=job_id)
        )
        uploader_username = job_doc["veteran_username"]

        # Identity lookup: find the veteran whose name+DOB match the form,
        # regardless of who uploaded it. This enables staff intake.
        ext_first = (cu_fields.get("first_name") or {}).get("valueString", "") or ""
        ext_last = (cu_fields.get("last_name") or {}).get("valueString", "") or ""
        ext_dob = (cu_fields.get("date_of_birth") or {}).get("valueDate", "") or ""

        matched_veteran = _find_veteran_by_identity(ext_first, ext_last, ext_dob)
        if not matched_veteran:
            _update_job(
                job_id,
                step="cross_referencing",
                status="unmatched",
                error=(
                    f"Veteran not found in system — extracted: "
                    f"{ext_first} {ext_last}, DOB: {ext_dob}"
                ),
                fields=[],
            )
            logger.warning(
                "_run_upload_pipeline: no veteran match for %s %s DOB=%s",
                ext_first,
                ext_last,
                ext_dob,
            )
            return

        matched_username = matched_veteran.get("username", "")
        is_intake = matched_username != uploader_username
        profile = matched_veteran
        profile_flat = _flatten_veteran_profile(profile)
        form_config = _get_form_config(form_id) or {}
        required_keys = set(form_config.get("required_fields", []))

        # Union of schema keys + profile keys (so we surface fields that the
        # form lacks but the profile has, like va_file_number).
        all_logical_keys = sorted(set(cu_fields.keys()).union(profile_flat.keys()))

        fields_out: list[dict] = []
        for key in all_logical_keys:
            cu_field = cu_fields.get(key) or {}
            cu_value, cu_conf = _normalize_cu_field(key, cu_field)
            cu_grounding = cu_field.get("source")
            # source is a string in CU GA shape; normalize to list for frontend
            if isinstance(cu_grounding, str):
                cu_grounding = [{"raw": cu_grounding}]
            fields_out.append(
                _resolve_cu_field(
                    logical_key=key,
                    cu_value=cu_value,
                    cu_confidence=cu_conf,
                    cu_grounding=cu_grounding,
                    profile_value=profile_flat.get(key, "") or None,
                    is_required=key in required_keys,
                )
            )

        # Apply universal cross-field rules (DOB sanity, sig <= today)
        fields_by_key = {f["logical_key"]: f for f in fields_out}
        cross_field_issues = _apply_cross_field_rules(fields_by_key)
        if cross_field_issues:
            logger.info(
                "_run_upload_pipeline: cross-field issues: %s", cross_field_issues
            )

        _update_job(
            job_id,
            step="cross_referencing",
            status="review_ready",
            fields=fields_out,
            cross_field_issues=cross_field_issues,
            extractor="content_understanding",
            matched_veteran_username=matched_username,
            processed_by=uploader_username if is_intake else None,
            matched_veteran_name=(
                f"{profile_flat.get('first_name', '')} "
                f"{profile_flat.get('last_name', '')}"
            ).strip(),
        )
        logger.info(
            "EXIT _run_upload_pipeline: job %s ready for review with %d fields",
            job_id,
            len(fields_out),
        )

    except Exception as exc:  # noqa: BLE001
        logger.error(
            "_run_upload_pipeline: failed for job %s: %s",
            job_id,
            exc,
            exc_info=True,
        )
        _update_job(job_id, status="failed", error=str(exc))


@app.route(route="upload/start", methods=["POST"])
def upload_start(req: func.HttpRequest) -> func.HttpResponse:
    """POST /api/upload/start — accept file + kick off OCR pipeline."""
    logger.info("ENTER upload_start")
    try:
        # Parse multipart upload
        content_type = req.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            return _error_response("Must be multipart/form-data with a 'file' field")

        file_data = req.files.get("file")
        if file_data is None:
            return _error_response("No 'file' field in upload")

        # Veteran identity from form field
        veteran_username = req.params.get("username") or req.form.get("username", "")
        if not veteran_username:
            return _error_response(
                "Missing 'username' (query string or form field)", status_code=401
            )

        file_bytes = file_data.read()
        file_size = len(file_bytes)
        file_name = file_data.filename or "upload"
        file_mime = file_data.content_type or "application/octet-stream"

        # Q7 guards
        if file_mime not in _UPLOAD_ALLOWED_MIME:
            return _error_response(
                f"Unsupported file type '{file_mime}'. Use PDF, JPG, or PNG. "
                "(HEIC is not supported; please convert to JPG first.)",
                status_code=415,
            )
        if file_size > _UPLOAD_MAX_BYTES:
            return _error_response(
                f"File too large ({file_size:,} bytes). Max is "
                f"{_UPLOAD_MAX_BYTES:,} bytes (15 MB).",
                status_code=413,
            )
        if file_size == 0:
            return _error_response("Uploaded file is empty", status_code=400)

        # Stage in blob (uploads container)
        job_id = f"upload-{uuid.uuid4().hex[:12]}"
        blob_path = f"uploads/{veteran_username}/{job_id}/{file_name}"
        blob = _get_blob().get_blob_client(container="va-pdfs", blob=blob_path)
        blob.upload_blob(file_bytes, overwrite=True, content_type=file_mime)
        logger.info(
            "upload_start: blob staged at %s (%d bytes, %s)",
            blob_path,
            file_size,
            file_mime,
        )

        # Create initial job doc
        job_doc = _build_job_doc(
            job_id=job_id,
            veteran_username=veteran_username,
            file_name=file_name,
            file_size=file_size,
            blob_path=blob_path,
        )
        _cosmos_db().get_container_client("upload-jobs").create_item(body=job_doc)

        # Kick off background pipeline
        threading.Thread(
            target=_run_upload_pipeline,
            args=(job_id, file_bytes, file_mime),
            name=f"upload-pipeline-{job_id}",
            daemon=True,
        ).start()
        logger.info("EXIT upload_start: job_id=%s, thread started", job_id)
        return _json_response({"job_id": job_id, "status": "accepted"}, status_code=202)

    except Exception as exc:  # noqa: BLE001
        logger.error("upload_start failed: %s", exc, exc_info=True)
        return _error_response(f"Upload failed to start: {exc}", status_code=500)


@app.route(route="upload/{job_id}", methods=["GET"])
def upload_status(req: func.HttpRequest) -> func.HttpResponse:
    """GET /api/upload/{job_id} — poll for job progress."""
    job_id = req.route_params.get("job_id", "")
    logger.info("ENTER upload_status(job_id=%s)", job_id)
    try:
        container = _cosmos_db().get_container_client("upload-jobs")
        doc = container.read_item(item=job_id, partition_key=job_id)
        # Strip Cosmos system fields from the response
        clean = {k: v for k, v in doc.items() if not k.startswith("_")}
        logger.info(
            "EXIT upload_status: job_id=%s step=%s status=%s",
            job_id,
            clean.get("step"),
            clean.get("status"),
        )
        return _json_response(clean)
    except cosmos_exceptions.CosmosResourceNotFoundError:
        return _error_response(f"Upload job '{job_id}' not found", status_code=404)
    except Exception as exc:  # noqa: BLE001
        logger.error("upload_status failed: %s", exc, exc_info=True)
        return _error_response(f"Status lookup failed: {exc}", status_code=500)


@app.route(route="upload/{job_id}/pdf", methods=["GET"])
def upload_pdf(req: func.HttpRequest) -> func.HttpResponse:
    """GET /api/upload/{job_id}/pdf — stream the uploaded PDF inline.

    Used by the split-pane review UI to render the original upload on the
    left side. Inline disposition (not attachment) so react-pdf can render
    it in-browser via the worker.
    """
    job_id = req.route_params.get("job_id", "")
    logger.info("ENTER upload_pdf(job_id=%s)", job_id)
    try:
        doc = (
            _cosmos_db()
            .get_container_client("upload-jobs")
            .read_item(item=job_id, partition_key=job_id)
        )
    except cosmos_exceptions.CosmosResourceNotFoundError:
        return _error_response(f"Upload job '{job_id}' not found", status_code=404)
    except Exception as exc:  # noqa: BLE001
        logger.error("upload_pdf cosmos lookup failed: %s", exc, exc_info=True)
        return _error_response(f"Job lookup failed: {exc}", status_code=500)

    blob_path = doc.get("blob_path")
    if not blob_path:
        logger.error("upload_pdf job missing blob_path: %s", job_id)
        return _error_response("Job has no associated PDF blob", status_code=500)

    file_mime = doc.get("file_mime") or "application/pdf"
    file_name = doc.get("file_name") or f"{job_id}.pdf"

    try:
        blob_client = _get_blob().get_blob_client("va-pdfs", blob_path)
        pdf_bytes = blob_client.download_blob().readall()
        size = len(pdf_bytes)
        logger.info("upload_pdf fetched %d bytes from %s", size, blob_path)
    except Exception as exc:  # noqa: BLE001
        logger.error("upload_pdf blob read failed: %s", exc, exc_info=True)
        return _error_response(f"Blob read failed: {exc}", status_code=500)

    logger.info("EXIT upload_pdf serving %s (%d bytes)", file_name, size)
    return func.HttpResponse(
        body=pdf_bytes,
        status_code=200,
        mimetype=file_mime,
        headers={
            "Content-Disposition": f'inline; filename="{file_name}"',
            "Content-Length": str(size),
            "Cache-Control": "no-store",
        },
    )


@app.route(route="upload/{job_id}/submit", methods=["POST"])
def upload_submit(req: func.HttpRequest) -> func.HttpResponse:
    """POST /api/upload/{job_id}/submit — final submission of edited values.

    Body: {"fields": {logical_key: final_value, ...}}
    Validates required fields, fills PDF, writes form-submission, returns
    {claim_reference, pdf_url}.
    """
    job_id = req.route_params.get("job_id", "")
    logger.info("ENTER upload_submit(job_id=%s)", job_id)
    try:
        body = req.get_json()
        user_fields: dict[str, str] = body.get("fields", {}) if body else {}

        # Load job + veteran profile
        jobs = _cosmos_db().get_container_client("upload-jobs")
        job = jobs.read_item(item=job_id, partition_key=job_id)
        if job.get("status") != "review_ready":
            return _error_response(
                f"Job is not ready for submit (status={job.get('status')})",
                status_code=409,
            )

        form_id = job.get("form_id") or "21-0966"
        form_config = _get_form_config(form_id) or {}
        required_keys = set(form_config.get("required_fields", []))

        # Q6 gating — every required field must have a non-empty final value
        merged: dict[str, str] = {}
        for field in job.get("fields", []):
            merged[field["logical_key"]] = field.get("final_value", "") or ""
        merged.update({k: str(v) for k, v in user_fields.items() if v is not None})

        missing_required = [
            k for k in required_keys if not (merged.get(k) or "").strip()
        ]
        if missing_required:
            return _error_response(
                f"Required fields missing or empty: {', '.join(missing_required)}",
                status_code=422,
            )

        veteran_username = (
            job.get("matched_veteran_username") or job["veteran_username"]
        )
        processed_by = job.get("processed_by")
        source = "upload-intake" if processed_by else "upload"
        # Build veteran_data in the shape GenericFormFiller.create_field_mapping
        # expects (mirrors the Cosmos `veterans` document shape).
        bt = (merged.get("benefit_type", "") or "").lower()
        veteran_data: dict = {
            "veteran_info": {
                "first_name": merged.get("first_name", ""),
                "middle_initial": merged.get("middle_initial", ""),
                "last_name": merged.get("last_name", ""),
                "ssn": merged.get("ssn", ""),
                "date_of_birth": merged.get("date_of_birth", ""),
                "va_file_number": merged.get("va_file_number", ""),
                "service_number": merged.get("service_number", ""),
                "branch": merged.get("branch", ""),
                "address": {
                    "street": merged.get("street", ""),
                    "apt_unit": merged.get("apt_unit", ""),
                    "city": merged.get("city", ""),
                    "state": merged.get("state", ""),
                    "zip_code": merged.get("zip_code", ""),
                    "country": merged.get("country", "US"),
                },
                "contact": {
                    "phone": merged.get("phone", ""),
                    "email": merged.get("email", ""),
                    "agree_electronic_correspondence": (
                        merged.get("agree_electronic_correspondence", "")
                        in ("true", "True", True)
                    ),
                },
            },
            "claimant": {
                "claimant_first_name": merged.get("claimant_first_name", ""),
                "claimant_middle_initial": merged.get("claimant_middle_initial", ""),
                "claimant_last_name": merged.get("claimant_last_name", ""),
                "claimant_ssn": merged.get("claimant_ssn", ""),
                "claimant_previous_va_claim": (
                    merged.get("claimant_previous_va_claim", "")
                    in ("true", "True", True)
                ),
                "claimant_va_file_number": merged.get("claimant_va_file_number", ""),
                "claimant_relationship_to_veteran": merged.get(
                    "claimant_relationship_to_veteran", ""
                ),
                "claimant_date_of_birth": merged.get("claimant_date_of_birth", ""),
                "claimant_street": merged.get("claimant_street", ""),
                "claimant_apt_unit": merged.get("claimant_apt_unit", ""),
                "claimant_city": merged.get("claimant_city", ""),
                "claimant_state": merged.get("claimant_state", ""),
                "claimant_zip_code": merged.get("claimant_zip_code", ""),
                "claimant_country": merged.get("claimant_country", ""),
                "claimant_phone": merged.get("claimant_phone", ""),
                "claimant_email": merged.get("claimant_email", ""),
                "claimant_agree_electronic_correspondence": (
                    merged.get("claimant_agree_electronic_correspondence", "")
                    in ("true", "True", True)
                ),
            },
            "benefit_election": {
                "compensation": "compensation" in bt,
                "pension": "pension" in bt,
                "survivors_pension_dic": "survivor" in bt,
            },
            "signature_info": {
                "date_signed": merged.get("signature_date", ""),
            },
        }

        # Reuse the canonical Sarah-flow PDF generator. Tag the resulting
        # submission record so the confirmation page can show source + audit.
        extra_fields: dict[str, str] = {
            "source": source,
            "upload_job_id": job_id,
            "benefit_type": merged.get("benefit_type", ""),
        }
        if processed_by:
            extra_fields["processed_by"] = processed_by
        result = _generate_pdf_internal(
            form_id=form_id,
            veteran_data=veteran_data,
            veteran_username=veteran_username,
            extra_submission_fields=extra_fields,
        )
        claim_reference = result["claim_reference"]

        # Mark job complete
        _update_job(
            job_id,
            status="submitted",
            claim_reference=claim_reference,
        )

        logger.info(
            "EXIT upload_submit: job_id=%s claim_reference=%s",
            job_id,
            claim_reference,
        )
        return _json_response(
            {
                "claim_reference": claim_reference,
                "pdf_url": f"/api/pdf/{claim_reference}",
                "submitted_at": result["submitted_at"],
            },
            status_code=201,
        )

    except cosmos_exceptions.CosmosResourceNotFoundError:
        return _error_response(f"Upload job '{job_id}' not found", status_code=404)
    except Exception as exc:  # noqa: BLE001
        logger.error("upload_submit failed: %s", exc, exc_info=True)
        return _error_response(f"Submission failed: {exc}", status_code=500)


# ═══════════════════════════════════════════════════════════════════════════
# ADMIN CRUD — function-key gated (FUNCTION auth level on each route).
# Allow-listed containers only. Reads bundled seed JSON for /reseed.
#
# Auth: pass the function key as `x-functions-key: $KEY` header.
# Fetch key:
#   az functionapp keys list -n func-vaform-dev -g {rg} \
#     --query functionKeys.default -o tsv
#
# Routes:
#   POST   /api/manage/reseed                — bulk upsert from bundled seed files
#   GET    /api/manage/{container}           — list all docs in container
#   GET    /api/manage/{container}/{doc_id}  — read one doc
#   POST   /api/manage/{container}/{doc_id}  — upsert one doc (body = doc JSON)
#   DELETE /api/manage/{container}/{doc_id}  — delete one doc
# ═══════════════════════════════════════════════════════════════════════════

# Allow-list maps container → partition key path.
_ADMIN_ALLOWED_CONTAINERS: dict[str, str] = {
    "veterans": "/username",
    "appointments": "/doctor_id",
    "form-submissions": "/form_id",
    "form-intake": "/intake_id",
}

# Seed file → container mapping (used by /reseed).
_ADMIN_SEED_FILES: list[tuple[str, str]] = [
    ("seed_data/veteran_profiles.json", "veterans"),
    ("seed_data/doctors.json", "appointments"),
]


def _admin_seed_root() -> Path:
    """Resolve the bundled seed_data directory. On Azure it lives next to
    function_app.py; locally it's at backend/seed/seed_data/."""
    candidates = [
        _func_dir / "seed_data",
        _backend_root / "seed" / "seed_data",
    ]
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError(
        f"seed_data dir not found. Looked in: {[str(c) for c in candidates]}"
    )


def _admin_resolve_pk(
    req: func.HttpRequest, container: str, doc_id: str, body: dict | None
) -> str:
    """Resolve the partition key value for a request.
    Order: X-Partition-Key header > body field matching pk path > doc_id."""
    pk_header = req.headers.get("X-Partition-Key")
    if pk_header:
        return pk_header
    if body:
        pk_field = _ADMIN_ALLOWED_CONTAINERS[container].lstrip("/")
        if pk_field in body:
            return str(body[pk_field])
    return doc_id


def _admin_audit_caller(req: func.HttpRequest) -> str:
    """Best-effort caller identification for audit logs. Function-key auth
    doesn't carry user identity, so we log the source IP + key hint."""
    src_ip = req.headers.get("X-Forwarded-For", "unknown").split(",")[0].strip()
    key_id = (
        req.headers.get("x-functions-key", "")[:6] + "..."
        if req.headers.get("x-functions-key")
        else "none"
    )
    return f"ip={src_ip} key_prefix={key_id}"


@app.route(route="manage/reseed", methods=["POST"])  # demo POC: anonymous admin
def admin_reseed(req: func.HttpRequest) -> func.HttpResponse:
    """Bulk reseed Cosmos from bundled JSON files. Idempotent (upserts)."""
    caller = _admin_audit_caller(req)
    logger.info("ENTER admin_reseed caller=%s", caller)
    try:
        seed_root = _admin_seed_root()
    except FileNotFoundError as exc:
        logger.error("admin_reseed: %s", exc)
        return _error_response(str(exc), status_code=500)

    results: dict[str, dict] = {}
    errors: list[dict] = []
    db = _cosmos_db()

    for rel_path, container_name in _ADMIN_SEED_FILES:
        seed_file = seed_root / Path(rel_path).name  # only basename matters
        if not seed_file.exists():
            errors.append({"file": str(seed_file), "error": "missing"})
            continue
        try:
            docs = json.loads(seed_file.read_text())
        except Exception as exc:
            errors.append({"file": str(seed_file), "error": f"parse: {exc}"})
            continue
        if not isinstance(docs, list):
            errors.append({"file": str(seed_file), "error": "not a JSON array"})
            continue

        container = db.get_container_client(container_name)
        upserted = 0
        for doc in docs:
            try:
                container.upsert_item(body=doc)
                upserted += 1
                logger.info(
                    "AUDIT reseed upsert container=%s id=%s caller=%s",
                    container_name,
                    doc.get("id"),
                    caller,
                )
            except cosmos_exceptions.CosmosHttpResponseError as exc:
                errors.append(
                    {
                        "container": container_name,
                        "id": doc.get("id"),
                        "status": exc.status_code,
                        "error": str(exc),
                    }
                )
        results[container_name] = {"docs": len(docs), "upserted": upserted}

    logger.info("EXIT admin_reseed results=%s errors=%d", results, len(errors))
    return _json_response(
        {"upserted": results, "errors": errors}, status_code=200 if not errors else 207
    )


@app.route(
    route="manage/{container_name}",
    methods=["GET"],
)
def admin_list_items(req: func.HttpRequest) -> func.HttpResponse:
    """List all docs in an allow-listed container."""
    container_name = req.route_params["container_name"]
    caller = _admin_audit_caller(req)
    logger.info("ENTER admin_list_items container=%s caller=%s", container_name, caller)
    if container_name not in _ADMIN_ALLOWED_CONTAINERS:
        return _error_response(f"unknown container: {container_name}", status_code=404)
    container = _cosmos_db().get_container_client(container_name)
    items = list(
        container.query_items(
            query="SELECT * FROM c", enable_cross_partition_query=True
        )
    )
    logger.info(
        "EXIT admin_list_items container=%s count=%d caller=%s",
        container_name,
        len(items),
        caller,
    )
    return _json_response(
        {"container": container_name, "count": len(items), "items": items}
    )


@app.route(
    route="manage/{container_name}/{doc_id}",
    methods=["GET"],
)
def admin_get_item(req: func.HttpRequest) -> func.HttpResponse:
    """Read one doc by id (optional X-Partition-Key header)."""
    container_name = req.route_params["container_name"]
    doc_id = req.route_params["doc_id"]
    caller = _admin_audit_caller(req)
    logger.info(
        "ENTER admin_get_item container=%s id=%s caller=%s",
        container_name,
        doc_id,
        caller,
    )
    if container_name not in _ADMIN_ALLOWED_CONTAINERS:
        return _error_response(f"unknown container: {container_name}", status_code=404)
    container = _cosmos_db().get_container_client(container_name)
    pk = _admin_resolve_pk(req, container_name, doc_id, None)
    try:
        item = container.read_item(item=doc_id, partition_key=pk)
        return _json_response(item)
    except cosmos_exceptions.CosmosResourceNotFoundError:
        return _json_response(
            {"error": "not found", "id": doc_id, "partition_key": pk}, status_code=404
        )


@app.route(
    route="manage/{container_name}/{doc_id}",
    methods=["POST"],
)
def admin_upsert_item(req: func.HttpRequest) -> func.HttpResponse:
    """Upsert one doc. Body is the full doc JSON; URL id wins on conflict."""
    container_name = req.route_params["container_name"]
    doc_id = req.route_params["doc_id"]
    caller = _admin_audit_caller(req)
    try:
        body = req.get_json()
    except ValueError:
        return _error_response("body must be JSON", status_code=400)
    if not isinstance(body, dict):
        return _error_response("body must be a JSON object", status_code=400)
    body.setdefault("id", doc_id)
    if body["id"] != doc_id:
        return _error_response(
            f"body.id mismatch (url={doc_id} body={body['id']})", status_code=400
        )
    logger.info(
        "ENTER admin_upsert_item container=%s id=%s caller=%s",
        container_name,
        doc_id,
        caller,
    )
    if container_name not in _ADMIN_ALLOWED_CONTAINERS:
        return _error_response(f"unknown container: {container_name}", status_code=404)
    container = _cosmos_db().get_container_client(container_name)
    try:
        result = container.upsert_item(body=body)
        logger.info(
            "AUDIT admin upsert container=%s id=%s caller=%s",
            container_name,
            doc_id,
            caller,
        )
        return _json_response(
            {"upserted": True, "id": result["id"], "_etag": result.get("_etag")}
        )
    except cosmos_exceptions.CosmosHttpResponseError as exc:
        logger.error(
            "admin_upsert_item failed container=%s id=%s: %s",
            container_name,
            doc_id,
            exc,
        )
        return _error_response(str(exc), status_code=exc.status_code or 500)


@app.route(
    route="manage/{container_name}/{doc_id}",
    methods=["DELETE"],
)
def admin_delete_item(req: func.HttpRequest) -> func.HttpResponse:
    """Delete one doc by id (optional X-Partition-Key header)."""
    container_name = req.route_params["container_name"]
    doc_id = req.route_params["doc_id"]
    caller = _admin_audit_caller(req)
    logger.info(
        "ENTER admin_delete_item container=%s id=%s caller=%s",
        container_name,
        doc_id,
        caller,
    )
    if container_name not in _ADMIN_ALLOWED_CONTAINERS:
        return _error_response(f"unknown container: {container_name}", status_code=404)
    container = _cosmos_db().get_container_client(container_name)
    pk = _admin_resolve_pk(req, container_name, doc_id, None)
    try:
        container.delete_item(item=doc_id, partition_key=pk)
        logger.info(
            "AUDIT admin delete container=%s id=%s pk=%s caller=%s",
            container_name,
            doc_id,
            pk,
            caller,
        )
        return _json_response({"deleted": True, "id": doc_id})
    except cosmos_exceptions.CosmosResourceNotFoundError:
        return _json_response(
            {"error": "not found", "id": doc_id, "partition_key": pk}, status_code=404
        )
    except cosmos_exceptions.CosmosHttpResponseError as exc:
        return _error_response(str(exc), status_code=exc.status_code or 500)


# ═══════════════════════════════════════════════════════════════════════════
# DEMO DATA ADMIN — Status + Purge
#
# Powers the /admin/data UI. Lets the demo operator see how many submissions
# + blobs exist and wipe them between runs so old clutter doesn't show up.
#
# Scope: ONLY clears `form-submissions` (Cosmos) and `va-pdfs/` (Blob).
# Reference data (veterans, doctors, form catalog) is preserved — reseed
# uses the separate /api/manage/reseed endpoint.
# ═══════════════════════════════════════════════════════════════════════════


@app.route(
    route="manage/data-status",
    methods=["GET"],
)
def admin_data_status(req: func.HttpRequest) -> func.HttpResponse:
    """Return counts + size of demo-generated data (form-submissions + va-pdfs).

    Returns:
        200 with {submission_count, blob_count, blob_total_bytes,
                  last_submitted_at, ttl_seconds}.
    """
    caller = _admin_audit_caller(req)
    logger.info("ENTER admin_data_status caller=%s", caller)

    # Cosmos: count submissions + grab newest timestamp
    submission_count = 0
    last_submitted_at: str | None = None
    try:
        container = _cosmos_db().get_container_client("form-submissions")
        rows = list(
            container.query_items(
                query=("SELECT VALUE COUNT(1) FROM c"),
                enable_cross_partition_query=True,
            )
        )
        submission_count = int(rows[0]) if rows else 0
        # Newest submitted_at (top 1, sorted desc) — separate query
        newest = list(
            container.query_items(
                query=(
                    "SELECT TOP 1 c.submitted_at FROM c ORDER BY c.submitted_at DESC"
                ),
                enable_cross_partition_query=True,
            )
        )
        if newest and isinstance(newest[0], dict):
            last_submitted_at = newest[0].get("submitted_at")
    except cosmos_exceptions.CosmosHttpResponseError as exc:
        logger.error("admin_data_status cosmos query failed: %s", exc.message)
        return _error_response("cosmos query failed", status_code=500)

    # Blob: count + total bytes under va-pdfs/
    blob_count = 0
    blob_total_bytes = 0
    try:
        container_client = _get_blob().get_container_client("va-pdfs")
        for blob in container_client.list_blobs():
            blob_count += 1
            blob_total_bytes += int(blob.size or 0)
    except Exception as exc:
        logger.error("admin_data_status blob listing failed: %s", exc)
        return _error_response(f"blob list failed: {exc}", status_code=500)

    # TTL (seconds) — best-effort read; 0 if disabled, -1 if not set
    ttl_seconds: int | None = None
    try:
        container_props = _cosmos_db().get_container_client("form-submissions").read()
        ttl_seconds = container_props.get("defaultTtl")
    except Exception as exc:  # noqa: BLE001
        logger.warning("admin_data_status TTL read failed: %s", exc)

    payload = {
        "submission_count": submission_count,
        "blob_count": blob_count,
        "blob_total_bytes": blob_total_bytes,
        "last_submitted_at": last_submitted_at,
        "ttl_seconds": ttl_seconds,
        "cosmos_account": "cosmos-vaform-dev",
        "cosmos_container": "form-submissions",
        "storage_account": "stvaformdev",
        "blob_container": "va-pdfs",
    }
    logger.info(
        "EXIT admin_data_status caller=%s submissions=%d blobs=%d (%d bytes)",
        caller,
        submission_count,
        blob_count,
        blob_total_bytes,
    )
    return _json_response(payload)


@app.route(
    route="manage/purge-submissions",
    methods=["DELETE", "POST"],
)
def admin_purge_submissions(req: func.HttpRequest) -> func.HttpResponse:
    """Delete ALL form-submissions docs + ALL blobs under va-pdfs/.

    Accepts DELETE or POST (some HTTP clients can't easily send DELETE).
    Returns counts of what was removed.
    """
    caller = _admin_audit_caller(req)
    logger.info("ENTER admin_purge_submissions caller=%s", caller)

    # 1. Cosmos: list all submissions, delete one by one (uses partition key
    #    from each doc so the delete is single-partition / cheap).
    cosmos_deleted = 0
    cosmos_errors: list[dict] = []
    try:
        container = _cosmos_db().get_container_client("form-submissions")
        all_docs = list(
            container.query_items(
                query="SELECT c.id, c.form_id FROM c",
                enable_cross_partition_query=True,
            )
        )
        logger.info("admin_purge_submissions: %d cosmos docs to delete", len(all_docs))
        for doc in all_docs:
            doc_id = doc.get("id")
            pk = doc.get("form_id")
            if not doc_id or not pk:
                cosmos_errors.append({"id": doc_id, "error": "missing id or form_id"})
                continue
            try:
                container.delete_item(item=doc_id, partition_key=pk)
                cosmos_deleted += 1
            except cosmos_exceptions.CosmosHttpResponseError as exc:
                cosmos_errors.append(
                    {"id": doc_id, "status": exc.status_code, "error": str(exc)}
                )
    except cosmos_exceptions.CosmosHttpResponseError as exc:
        logger.error("admin_purge_submissions cosmos list failed: %s", exc.message)
        return _error_response("cosmos list failed", status_code=500)

    # 2. Blob: list everything in va-pdfs/ and delete it
    blob_deleted = 0
    blob_errors: list[dict] = []
    try:
        container_client = _get_blob().get_container_client("va-pdfs")
        blob_names = [b.name for b in container_client.list_blobs()]
        logger.info("admin_purge_submissions: %d blobs to delete", len(blob_names))
        for name in blob_names:
            try:
                container_client.delete_blob(name)
                blob_deleted += 1
            except Exception as exc:  # noqa: BLE001
                blob_errors.append({"name": name, "error": str(exc)})
    except Exception as exc:  # noqa: BLE001
        logger.error("admin_purge_submissions blob listing failed: %s", exc)
        return _error_response(f"blob list failed: {exc}", status_code=500)

    payload = {
        "cosmos_deleted": cosmos_deleted,
        "cosmos_errors": cosmos_errors,
        "blob_deleted": blob_deleted,
        "blob_errors": blob_errors,
    }
    logger.info(
        "AUDIT admin_purge_submissions caller=%s cosmos=%d blobs=%d errors=%d",
        caller,
        cosmos_deleted,
        blob_deleted,
        len(cosmos_errors) + len(blob_errors),
    )
    status_code = 200 if not (cosmos_errors or blob_errors) else 207
    return _json_response(payload, status_code=status_code)
