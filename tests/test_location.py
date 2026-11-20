from sosuke.location import classify, is_outside_us, is_us_remote, matches_home, relocation_quote

HOME = ["Denver", "Boulder", "Austin"]


def test_home_areas_and_suburbs():
    assert matches_home("Denver, CO", HOME)
    assert matches_home("Round Rock, TX", HOME)
    assert matches_home("Louisville, CO - Hybrid", HOME)
    assert not matches_home("Dallas, TX", HOME)


def test_us_remote():
    assert is_us_remote("Remote")
    assert is_us_remote("Remote - US")
    assert is_us_remote("San Francisco, CA, US; Remote, US")
    assert is_us_remote("United States | Remote")
    assert not is_us_remote("Remote Poland")
    assert not is_us_remote("Chile, Remote")
    assert not is_us_remote("Remote - EMEA")
    assert not is_us_remote("New York, NY")


def test_relocation_quote_found():
    desc = "Great team. Figma also offers interns a housing stipend and travel reimbursement. Apply now."
    assert relocation_quote(desc) == "Figma also offers interns a housing stipend and travel reimbursement."


def test_relocation_negative_and_missing():
    assert relocation_quote("We do not offer relocation assistance for this role.") == ""
    assert relocation_quote("Competitive pay and free snacks.") == ""


def test_classify_uses_title_city():
    assert classify("In-Office", "", HOME, title="Product Manager Intern - Austin, TX")[0] == "home"
    assert classify("Remote - US", "", HOME)[0] == "remote"
    group, quote = classify("Seattle, WA", "Relocation assistance is provided.", HOME)
    assert group == "other" and "Relocation assistance" in quote


def test_outside_us():
    assert is_outside_us("Toronto")
    assert is_outside_us("In-Office Product Manager Intern - Lisbon, PT")
    assert not is_outside_us("New York, NY")
    assert not is_outside_us("Toronto; New York, NY")
