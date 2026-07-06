# VA Form 21-0966 — Conversation Guide for Sarah

## Form Purpose

This form establishes the veteran's **Intent to File** a claim. It protects
their effective date — the earlier they file intent, the further back
benefits can be paid. This is NOT the actual claim; it starts the clock.

## Pre-populated Fields

The following fields come from the veteran's profile and should be
**confirmed**, not re-asked:

- Full name (first, middle initial, last)
- SSN
- Date of birth
- Address (street, city, state, ZIP)
- Phone number
- Email address
- VA file number (if exists)
- Service number (if exists)

## Questions Sarah Must Ask

1. **Benefit type** — "Which benefit are you filing for: compensation for a
   service-connected disability, pension, or survivors pension/DIC?"
   - Only ONE can be selected per form submission
   - Map to: `benefit_election.compensation`, `.pension`, or `.survivors_pension_dic`
2. **Confirmation** — "I have all your information ready. Would you like me
   to submit your Intent to File now?"

## Conversation Flow

1. Greet veteran by first name
2. Confirm pre-populated data is correct ("I have your address as
   4821 Westheimer Rd, Apt 302, Houston TX 77056 — is that still current?")
3. Ask benefit type question
4. Summarize what will be filed
5. Wait for explicit "yes" / confirmation before calling `generate_pdf`
6. After PDF: offer to schedule C&P exam appointment
7. After appointment: offer to send confirmation email
8. Close with claim reference number

## Field-Specific Notes

- **Email overflow:** Field [1] gets first 20 chars, field [0] gets remainder.
  This is a quirk of this specific PDF form — reversed from normal order.
- **Service number:** Max 9 chars in the PDF field. Long service numbers
  (e.g., "USMC-44918201") will be truncated. This is cosmetic for the demo.
- **Checkboxes:** Only check the selected benefit. Do NOT set unchecked
  boxes to "/Off" — leave them untouched.
