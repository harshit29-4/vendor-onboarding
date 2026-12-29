"""What a perfect reader would find on each sample document.

Used to test the rules without AI. The AI reader is measured against it later.
"""


def reading(v, name):
    """Return (kind, readable, fields) for one document of a sample vendor."""
    override = v["document_overrides"].get(name, {})
    if "replace_with" in override:
        return override["replace_with"], True, {}
    if v["scans"].get(name) == "unreadable":
        return name, False, {}
    form = {**v["form"], **override}
    fields = {
        "pan_card": {"pan": form["pan"], "name": form["legal_name"].upper()},
        "cancelled_cheque": {"account_number": form["account_number"], "ifsc": form["ifsc"],
                             "account_name": form["bank_account_name"].upper()},
        "gst_certificate": {"gstin": form["gstin"], "legal_name": form["legal_name"],
                            "trade_name": form["trade_name"]},
        "gst_declaration": {"pan": form["pan"], "name": form["legal_name"]},
        "incorporation_certificate": {"name": form["legal_name"]},
        "udyam_certificate": {"udyam_number": form["udyam_number"], "name": form["legal_name"]},
        "iso_certificate": {"name": form["legal_name"],
                            "expires": (v["iso"] or {}).get("expires")},
        "bank_change_letter": {"name": form["legal_name"],
                               "old_account_number": v.get("old_bank", {}).get("account_number"),
                               "new_account_number": form["account_number"],
                               "new_ifsc": form["ifsc"]},
    }[name]
    return name, True, fields
