"""Diagnostic script to understand the VA form's internal structure."""

from pypdf import PdfReader

reader = PdfReader("backend/pdf/VA_Form_21-0966_blank.pdf")

# 1. Check if XFA form
root = reader.trailer["/Root"]
acroform = root.get("/AcroForm")
if acroform:
    xfa = acroform.get("/XFA")
    print(f"XFA present: {xfa is not None}")
    if xfa:
        print(f"  XFA type: {type(xfa)}")
        if hasattr(xfa, "__len__"):
            print(f"  XFA length: {len(xfa)}")
    na = acroform.get("/NeedAppearances")
    print(f"NeedAppearances: {na}")
else:
    print("NO AcroForm found!")

# 2. Get all fields pypdf sees via get_fields()
fields = reader.get_fields()
if fields:
    print(f"\n=== get_fields() found {len(fields)} fields ===")
    for name, field in sorted(fields.items()):
        ft = field.get("/FT", "?")
        v = field.get("/V", "")
        print(f"  {name!r:60s}  FT={ft}")
else:
    print("\nNO FIELDS found by get_fields()!")

# 3. Check page annotations directly
for i, page in enumerate(reader.pages):
    annots_raw = page.get("/Annots", [])
    annots = annots_raw if isinstance(annots_raw, list) else list(annots_raw)
    print(f"\n=== Page {i}: {len(annots)} annotations ===")
    for j, annot_ref in enumerate(annots):
        annot = annot_ref.get_object()
        t = annot.get("/T", "(no /T)")
        ft = annot.get("/FT", "(inherited)")
        subtype = annot.get("/Subtype", "?")
        # Build full qualified name
        parts = []
        obj = annot
        while obj is not None:
            pt = obj.get("/T")
            if pt:
                parts.append(str(pt))
            parent = obj.get("/Parent")
            obj = parent.get_object() if parent else None
        parts.reverse()
        full_name = ".".join(parts)
        print(f"  [{j:2d}] full={full_name!r:60s}  T={t}  FT={ft}  Sub={subtype}")

# 4. Test: does update_page_form_field_values match our field names?
from pypdf import PdfWriter

writer = PdfWriter()
writer.append(reader)

# Try filling just ONE field and see if it takes
test_fields = {"F[0].Page_1[0].Veterans_First_Name[0]": "TESTVALUE"}
writer.update_page_form_field_values(None, test_fields, auto_regenerate=True)

# Now check if the value was actually set
for page in writer.pages:
    if "/Annots" not in page:
        continue
    for annot_ref in page["/Annots"]:
        annot = annot_ref.get_object()
        v = annot.get("/V")
        t = annot.get("/T")
        if v and "TEST" in str(v):
            print(f"\n*** FOUND FILLED FIELD: T={t}, V={v}")
        # Also check by name
        if t and "First_Name" in str(t):
            print(
                f"\n*** First_Name field: T={t}, V={v}, AP={annot.get('/AP', 'NONE')}"
            )
