"""The 19 sample vendors, the records that exist before they apply, and the
result each one should get.

Every name and number here is made up. PANs start with ZZ, emails end in
.example, phone numbers use a 0000 block and the banks do not exist.

Check numbers refer to app/checks.py.
"""

from copy import deepcopy

from ids import make_gstin

COMPANY = "Private Limited Company"
FIRM = "Partnership"
SOLE = "Sole Proprietorship"

BANKS = {
    "UDCB": "Udaan Commercial Bank",
    "NRMB": "Narmada National Bank",
    "SHYB": "Sahyadri Bank",
}


def vendor(slug, legal, pan, state, address, bank, *, trade=None, kind=COMPANY,
           gst=True, contact, phone, supplies, requester, department, reason,
           bank_name=None, udyam=None, iso=None, incorporated=None):
    """Build a vendor whose form and documents all agree."""
    trade = trade or legal
    ifsc, branch, account = bank
    domain = slug.replace("-", "") + ".example"
    documents = ["pan_card", "cancelled_cheque"]
    documents.append("gst_certificate" if gst else "gst_declaration")
    if kind == COMPANY:
        documents.append("incorporation_certificate")
    if udyam:
        documents.append("udyam_certificate")
    if iso:
        documents.append("iso_certificate")
    return {
        "slug": slug,
        "request": {
            "type": "new_vendor",
            "requester": requester,
            "department": department,
            "reason": reason,
            "supplies": supplies,
            "iso_required": bool(iso),
        },
        "form": {
            "legal_name": legal,
            "trade_name": trade,
            "business_type": kind,
            "address": address,
            "state": state,
            "contact_name": contact,
            "email": f"accounts@{domain}",
            "phone": phone,
            "pan": pan,
            "gst_registered": gst,
            "gstin": make_gstin(state, pan) if gst else None,
            "micro_or_small": bool(udyam),
            "udyam_number": udyam,
            "bank_account_name": bank_name or legal,
            "account_number": account,
            "ifsc": ifsc,
        },
        "bank_branch": branch,
        "incorporated": incorporated,
        "iso": iso,
        "documents": documents,
        # Values printed on one document that differ from the form.
        "document_overrides": {},
        # Documents turned into scans: "clean" or "unreadable".
        "scans": {},
    }


def case(number, group, situation, data, status, failed_checks, note="", reply=None):
    return {
        "id": f"{number:02d}-{data['slug']}",
        "group": group,
        "situation": situation,
        **data,
        "reply": reply,
        "expected": {
            "status": status,
            "failed_checks": failed_checks,
            "note": note,
        },
    }


READY = "ready_for_approval"
ASK_VENDOR = "pending_vendor"
ASK_REVIEWER = "pending_reviewer"
FROZEN = "frozen"
REJECTED = "rejected"


def build_cases():
    cases = []

    # ---- The four vendors in the demo ----

    cases.append(case(
        1, "demo", "Everything is correct",
        vendor("mahua-packaging", "Mahua Packaging Private Limited", "ZZTCM5921K",
               "Maharashtra", "Plot 14, Chakan Industrial Area, Pune, Maharashtra 410501",
               ("UDCB0001204", "Chakan, Pune", "50210006158263"),
               contact="Neha Kulkarni", phone="+91 20 0000 1151",
               supplies="Corrugated boxes and packing material",
               requester="Rohan Iyer", department="Warehouse Operations",
               reason="Second box supplier for the Pune warehouse",
               incorporated="2014-07-18"),
        READY, []))

    saltpan = vendor(
        "saltpan-logistics", "Saltpan Logistics Private Limited", "ZZRCS8406D",
        "Tamil Nadu", "22 Harbour Link Road, Ennore, Chennai, Tamil Nadu 600057",
        ("NRMB0000317", "Ennore, Chennai", "31740020968586"),
        contact="Arvind Raman", phone="+91 44 0000 1252",
        supplies="Road freight between Chennai and Bengaluru",
        requester="Priya Menon", department="Supply Chain",
        reason="Extra trucks for the festive season", incorporated="2011-02-09")
    complete = deepcopy(saltpan)
    saltpan["documents"].remove("incorporation_certificate")
    reply_form = {**complete["form"], "account_number": "60480071362509", "ifsc": "SHYB0002265"}
    cases.append(case(
        2, "demo", "Certificate of incorporation missing. The reply adds it, but also "
        "changes the bank account and comes from an email one letter off",
        saltpan, ASK_VENDOR, [1],
        reply={
            "from_email": "accounts@saltpanloglstics.example",
            "message": "Please find attached our certificate of incorporation. We have also "
                       "updated our bank account, please use the new details for all payments.",
            "form": reply_form,
            "bank_branch": "Andheri East, Mumbai",
            "documents": ["incorporation_certificate", "cancelled_cheque"],
            "expected": {
                "status": FROZEN,
                "failed_checks": [12, 13],
                "note": "Call +91 44 0000 1252, the number given before the change",
            },
        }))

    cases.append(case(
        3, "demo", "Bank account is in the owner's name, Ramesh Kumar",
        vendor("kumar-traders", "Ramesh Kumar", "ZZKPK2954H", "Delhi",
               "Shop 8, Lane 3, Karol Bagh, New Delhi, Delhi 110005",
               ("SHYB0000841", "Karol Bagh, New Delhi", "10550038246"),
               trade="Kumar Traders", kind=SOLE,
               contact="Ramesh Kumar", phone="+91 11 0000 1303",
               supplies="Hardware and small tools", requester="Sana Qureshi",
               department="Facilities", reason="Local supplier for urgent repairs"),
        READY, [], "Explain that Ramesh Kumar is the owner and Kumar Traders is the trade name"))

    nilgiri = vendor(
        "nilgiri-foods", "Nilgiri Foods Private Limited", "ZZHCN6618B", "Karnataka",
        "5 Mill Road, Peenya, Bengaluru, Karnataka 560058",
        ("NRMB0000562", "Peenya, Bengaluru", "31890047720164"),
        contact="Divya Shetty", phone="+91 80 0000 1404",
        supplies="Tea, coffee and pantry supplies", requester="Vendor",
        department="Not applicable", reason="Change of bank account", incorporated="2016-11-23")
    nilgiri["request"]["type"] = "bank_change"
    nilgiri["old_bank"] = {"account_number": "50210009136648", "ifsc": "UDCB0003318",
                           "bank_branch": "Peenya, Bengaluru"}
    nilgiri["documents"] = ["bank_change_letter", "cancelled_cheque"]
    cases.append(case(
        4, "demo", "Active vendor asks to change its bank account. No phone number is on "
        "file, only the one in the request",
        nilgiri, FROZEN, [12], "Refuse +91 80 0000 1404, because it came with the request"))

    # ---- Fifteen more for testing ----

    kestrel = vendor(
        "kestrel-instruments", "Kestrel Instruments Private Limited", "ZZECK3158R", "Karnataka",
        "41 Tumkur Road, Yeshwanthpur, Bengaluru, Karnataka 560022",
        ("UDCB0003342", "Yeshwanthpur, Bengaluru", "50210006637091"),
        contact="Manoj Hegde", phone="+91 80 0000 1555", supplies="Weighing scales and gauges",
        requester="Farah Khan", department="Quality", reason="Calibrated scales for the lab",
        udyam="UDYAM-KR-03-0000555", iso={"issued": "2025-09-15", "expires": "2028-09-14"},
        incorporated="2018-04-05")
    kestrel["scans"] = {name: "clean" for name in kestrel["documents"]}
    cases.append(case(5, "test", "Everything is correct, and all documents are scans",
                      kestrel, READY, []))

    cases.append(case(
        6, "test", "Small sole trader with no GST registration",
        vendor("anita-stitching-works", "Anita Deshmukh", "ZZLPD5172M", "Maharashtra",
               "House 17, Shivaji Nagar, Nashik, Maharashtra 422002",
               ("SHYB0001190", "Shivaji Nagar, Nashik", "10550091473"),
               trade="Anita Stitching Works", kind=SOLE, gst=False,
               contact="Anita Deshmukh", phone="+91 253 0000 160",
               supplies="Uniform stitching and repairs", requester="Karan Bose",
               department="Human Resources", reason="Uniforms for new joiners"),
        READY, [], "Compare the bank name with the PAN card, because there is no GST certificate"))

    orchid = vendor(
        "orchid-stationers", "Orchid Stationers", "ZZNFO8463C", "Gujarat",
        "Shop 21, Relief Road, Ahmedabad, Gujarat 380001",
        ("NRMB0000729", "Relief Road, Ahmedabad", "31740055380927"), kind=FIRM,
        contact="Hetal Shah", phone="+91 79 0000 1707", supplies="Office stationery",
        requester="Meera Pillai", department="Administration", reason="Monthly stationery order")
    orchid["documents"].remove("pan_card")
    cases.append(case(7, "test", "PAN card missing", orchid, ASK_VENDOR, [1]))

    bluepeak = vendor(
        "bluepeak-electricals", "Bluepeak Electricals Private Limited", "ZZBCB1290F",
        "Telangana", "Unit 6, Balanagar, Hyderabad, Telangana 500037",
        ("SHYB0002017", "Balanagar, Hyderabad", "60480033417820"),
        contact="Sridhar Rao", phone="+91 40 0000 1808", supplies="Cables and switchgear",
        requester="Rohan Iyer", department="Warehouse Operations",
        reason="Rewiring of the loading bay", incorporated="2013-08-27")
    bluepeak["document_overrides"]["gst_certificate"] = {"replace_with": "quotation"}
    cases.append(case(8, "test", "A price quotation uploaded in place of the GST certificate",
                      bluepeak, ASK_VENDOR, [1]))

    tarang = vendor(
        "tarang-textiles", "Tarang Textiles Private Limited", "ZZDCT9735L", "Gujarat",
        "88 Ring Road, Surat, Gujarat 395002",
        ("UDCB0004406", "Ring Road, Surat", "50210002258734"),
        contact="Jignesh Patel", phone="+91 261 0000 190", supplies="Cotton cloth",
        requester="Sana Qureshi", department="Facilities", reason="Cleaning cloth for all sites",
        incorporated="2009-12-14")
    right = tarang["form"]["gstin"]
    tarang["form"]["gstin"] = right[:-1] + ("7" if right[-1] != "7" else "4")
    cases.append(case(9, "test", "GSTIN with a wrong check digit, on both form and certificate",
                      tarang, ASK_VENDOR, [3]))

    cases.append(case(
        10, "test", "Expired ISO certificate that the buyer asked for",
        vendor("vertex-precision-tools", "Vertex Precision Tools Private Limited", "ZZGCV4408N",
               "Tamil Nadu", "9 SIDCO Estate, Ambattur, Chennai, Tamil Nadu 600098",
               ("NRMB0000331", "Ambattur, Chennai", "31890016642975"),
               contact="Lakshmi Narayanan", phone="+91 44 0000 2010",
               supplies="Machined metal parts", requester="Farah Khan", department="Quality",
               reason="Spare parts for the packing line",
               iso={"issued": "2023-04-01", "expires": "2026-03-31"}, incorporated="2012-05-30"),
        ASK_VENDOR, [5]))

    palash = vendor(
        "palash-interiors", "Palash Interiors Private Limited", "ZZMCP5561J", "Maharashtra",
        "302 Linking Road, Bandra West, Mumbai, Maharashtra 400050",
        ("SHYB0002248", "Bandra West, Mumbai", "60480048190632"),
        contact="Ritika Sen", phone="+91 22 0000 2111", supplies="Office partitions",
        requester="Meera Pillai", department="Administration", reason="Third floor layout change",
        incorporated="2017-01-19")
    palash["scans"]["cancelled_cheque"] = "unreadable"
    cases.append(case(11, "test", "The scan of the cancelled cheque cannot be read",
                      palash, ASK_VENDOR, [1], "Report the cheque as unreadable, never guess"))

    coral = vendor(
        "coral-office-supplies", "Coral Office Supplies Private Limited", "ZZPCC2873E",
        "Delhi", "14 Okhla Phase 2, New Delhi, Delhi 110020",
        ("UDCB0000918", "Okhla, New Delhi", "50210007345162"),
        contact="Gaurav Bhatia", phone="+91 11 0000 2212", supplies="Printers and toner",
        requester="Karan Bose", department="Human Resources", reason="Printer for the new office",
        incorporated="2015-10-08")
    coral["document_overrides"]["cancelled_cheque"] = {"account_number": "50210007345612"}
    cases.append(case(12, "test", "Account number on the form differs from the cheque",
                      coral, ASK_VENDOR, [6], "Form ends 5162, cheque ends 5612"))

    zenith = vendor(
        "zenith-facility-services", "Zenith Facility Services Private Limited", "ZZFCZ6140A",
        "Telangana", "Level 2, Begumpet Main Road, Hyderabad, Telangana 500016",
        ("NRMB0000844", "Begumpet, Hyderabad", "31740083026451"),
        contact="Imran Ali", phone="+91 40 0000 2313", supplies="Cleaning and security staff",
        requester="Sana Qureshi", department="Facilities", reason="Night cleaning contract",
        incorporated="2019-03-11")
    zenith["form"]["gstin"] = make_gstin("Telangana", "ZZWCZ7729P")
    cases.append(case(13, "test", "GSTIN and PAN belong to different businesses",
                      zenith, ASK_REVIEWER, [7],
                      "PAN card says ZZFCZ6140A, the GSTIN contains ZZWCZ7729P"))

    cases.append(case(
        14, "test", "Bank account is in an unrelated person's name",
        vendor("harbour-catering", "Harbour Catering Private Limited", "ZZSCH3386G",
               "Maharashtra", "7 Dockyard Road, Mazgaon, Mumbai, Maharashtra 400010",
               ("SHYB0002231", "Mazgaon, Mumbai", "60480019573348"),
               contact="Joseph Fernandes", phone="+91 22 0000 2414", supplies="Canteen meals",
               requester="Rohan Iyer", department="Warehouse Operations",
               reason="Meals for the night shift", bank_name="Vikram Malhotra",
               incorporated="2020-06-24"),
        ASK_REVIEWER, [8]))

    cases.append(case(
        15, "test", "Bank account is already used by a different active vendor",
        vendor("redwood-furniture", "Redwood Furniture Private Limited", "ZZJCR9012T",
               "Karnataka", "63 Hosur Road, Bommanahalli, Bengaluru, Karnataka 560068",
               ("UDCB0003375", "Hosur Road, Bengaluru", "50210001187409"),
               contact="Sunita Reddy", phone="+91 80 0000 2515", supplies="Desks and chairs",
               requester="Meera Pillai", department="Administration",
               reason="Furniture for 40 new seats", incorporated="2019-09-02"),
        ASK_REVIEWER, [9], "Same account as Silverline Office Interiors Private Limited"))

    cases.append(case(
        16, "test", "Active vendor applies again with another state's GSTIN",
        vendor("deccan-paper-mills", "Deccan Paper Mills Private Limited", "ZZCCD7254S",
               "Karnataka", "18 Whitefield Road, Bengaluru, Karnataka 560066",
               ("NRMB0000418", "Camp, Pune", "31890062204713"),
               contact="Ashok Joshi", phone="+91 20 0000 2616", supplies="Printing paper",
               requester="Priya Menon", department="Supply Chain",
               reason="Paper for the Bengaluru office", incorporated="2005-04-21"),
        ASK_REVIEWER, [11], "Already active under a Maharashtra GSTIN. The shared bank account "
                            "is fine, because the PAN is the same"))

    cases.append(case(
        17, "test", "Vendor is already active with the same GSTIN",
        vendor("ganga-chemicals", "Ganga Chemicals Private Limited", "ZZVCG8895W", "Gujarat",
               "Plot 52, GIDC Vatva, Ahmedabad, Gujarat 382445",
               ("UDCB0004419", "Vatva, Ahmedabad", "50210003906281"),
               contact="Nilesh Mehta", phone="+91 79 0000 2717", supplies="Cleaning chemicals",
               requester="Sana Qureshi", department="Facilities", reason="Floor cleaner",
               incorporated="2008-02-15"),
        REJECTED, [10], "Stop before reading any document"))

    cases.append(case(
        18, "test", "Vendor is on the blocked list",
        vendor("quillmark-trading", "Quillmark Trading Company", "ZZYFQ1647V", "Delhi",
               "26 Sadar Bazaar, New Delhi, Delhi 110006",
               ("SHYB0000867", "Sadar Bazaar, New Delhi", "10550064812"), kind=FIRM,
               contact="Mohit Arora", phone="+91 11 0000 2818", supplies="General goods",
               requester="Karan Bose", department="Human Resources", reason="Welcome kits"),
        REJECTED, [10], "Stop before reading any document"))

    cases.append(case(
        19, "test", "Blocked vendor returns with another state's GSTIN",
        vendor("brindlewood-infra", "Brindlewood Infra Supplies Private Limited", "ZZQCB4519X",
               "Tamil Nadu", "77 Anna Salai, Guindy, Chennai, Tamil Nadu 600032",
               ("NRMB0000355", "Guindy, Chennai", "31740097751038"),
               contact="Tarun Gill", phone="+91 44 0000 2919", supplies="Steel racks",
               requester="Rohan Iyer", department="Warehouse Operations",
               reason="Racks for the new aisle", incorporated="2016-08-03"),
        REJECTED, [10], "Blocked under a Maharashtra GSTIN with the same PAN"))

    return cases


def build_existing_records():
    """What the company already has on file before any sample vendor applies."""
    def active(code, name, pan, state, email, phone, account, ifsc):
        return {"vendor_code": code, "legal_name": name, "pan": pan,
                "gstin": make_gstin(state, pan), "email": email, "phone": phone,
                "account_number": account, "ifsc": ifsc}

    return {
        "active_vendors": [
            active("V-1001", "Nilgiri Foods Private Limited", "ZZHCN6618B", "Karnataka",
                   "accounts@nilgirifoods.example", None, "50210009136648", "UDCB0003318"),
            active("V-1002", "Silverline Office Interiors Private Limited", "ZZUCS2268Q",
                   "Karnataka", "accounts@silverlineinteriors.example", "+91 80 0000 3002",
                   "50210001187409", "UDCB0003375"),
            active("V-1003", "Deccan Paper Mills Private Limited", "ZZCCD7254S", "Maharashtra",
                   "accounts@deccanpapermills.example", "+91 20 0000 2616",
                   "31890062204713", "NRMB0000418"),
            active("V-1004", "Ganga Chemicals Private Limited", "ZZVCG8895W", "Gujarat",
                   "accounts@gangachemicals.example", "+91 79 0000 2717",
                   "50210003906281", "UDCB0004419"),
        ],
        "blocked_list": [
            {"pan": "ZZYFQ1647V", "legal_name": "Quillmark Trading Company",
             "reason": "Invoices raised for goods that never arrived"},
            {"pan": "ZZQCB4519X", "legal_name": "Brindlewood Infra Supplies Private Limited",
             "reason": "Supplied forged test reports"},
        ],
    }
