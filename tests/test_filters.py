from sosuke.filters import apply_filters, is_internship, matches_field, matches_season
from sosuke.models import Job
from sosuke.profile import Preferences


def job(title, location="Denver, CO", description="", remote=False):
    return Job(source="test", title=title, company="Acme", location=location,
               url=f"https://acme.example/{title}/{location}",
               description=description, remote=remote)


def test_internship_detection():
    assert is_internship(job("Product Management Intern"))
    assert is_internship(job("Data Analyst Internship"))
    assert not is_internship(job("Internal Tools Product Manager"))
    assert not is_internship(job("International Expansion Lead"))


def test_season_summer_2027_only():
    assert matches_season(job("PM Intern (Summer 2027)"))
    assert matches_season(job("PM Intern"))  # unspecified is kept
    assert not matches_season(job("PM Intern (Fall 2027)"))
    assert not matches_season(job("Spring 2027 Business Operations Internship"))
    assert not matches_season(job("PM Intern, Summer 2026"))
    assert not matches_season(job("Part-time Data Analyst Intern"))


def test_field_matching():
    p = Preferences(fields=["Product management"])
    assert matches_field(job("Associate Product Manager Intern"), p)
    assert not matches_field(job("Mechanical Engineering Intern"), p)


def test_apply_filters_end_to_end():
    p = Preferences()
    jobs = [
        job("Product Manager Intern", "Denver, CO"),                       # home: keep
        job("Data Analyst Intern", "Remote - US", remote=True),            # remote: keep
        job("Strategy Intern", "Seattle, WA", "Relocation assistance is provided."),  # keep
        job("Business Analyst Intern", "Chicago, IL"),                     # no relocation: drop
        job("Tax Operations Intern", "Denver, CO"),                        # excluded field: drop
        job("PhD Data Scientist Intern", "Denver, CO"),                    # wrong level: drop
        job("Product Manager Intern", "Toronto", "Relocation assistance is provided."),  # non-US
        job("Senior Product Manager", "Denver, CO"),                       # not an internship
    ]
    kept = apply_filters(jobs, p)
    assert [(j.title, j.location_group) for j in kept] == [
        ("Product Manager Intern", "home"),
        ("Data Analyst Intern", "remote"),
        ("Strategy Intern", "other"),
    ]
    assert kept[2].relocation_quote


def test_include_relocation_not_mentioned_toggle():
    p = Preferences(include_relocation_not_mentioned=True)
    kept = apply_filters([job("Business Analyst Intern", "Chicago, IL")], p)
    assert len(kept) == 1


def test_season_uses_source_terms():
    assert matches_season(Job("s", "PM Intern", "A", "Denver", "u", terms="Summer 2027"))
    assert not matches_season(Job("s", "PM Intern", "A", "Denver", "u", terms="Fall 2026, Winter 2027"))
    assert matches_season(Job("s", "PM Intern", "A", "Denver", "u", terms="N/A"))


def test_exclusions_check_company_name():
    from sosuke.filters import excluded_reason
    p = Preferences()
    assert excluded_reason(Job("s", "Data Analyst Intern", "Intermountain Health", "Remote", "u"), p) == "health"
    assert excluded_reason(Job("s", "Product Intern", "Tiny Co", "Denver", "u"), p) == ""


def test_finance_companies_skipped_fintech_kept():
    from sosuke.filters import excluded_company
    p = Preferences()
    assert excluded_company(Job("s", "Product Intern", "PIMCO", "Austin, TX", "u"), p) == "pimco"
    assert excluded_company(Job("s", "Data Intern", "EP Wealth Advisors", "Denver", "u"), p) == "wealth advisors"
    assert excluded_company(Job("s", "Product Intern", "Q2", "Austin, TX", "u"), p) == ""
    assert excluded_company(Job("s", "PM Intern", "Stripe", "Remote", "u"), p) == ""


def test_duplicate_listings_merge():
    from sosuke.filters import merge_duplicates
    a = Job("simplify", "Software Engineer Intern - Product", "Palantir", "Denver, CO",
            "https://jobs.lever.co/palantir/abc", terms="Summer 2027")
    b = Job("lever", "Software Engineer, Internship - Product", "Palantir", "Denver, CO",
            "https://jobs.lever.co/palantir/abc", description="Full description here")
    c = Job("greenhouse", "Other Intern", "Palantir", "Denver, CO", "https://jobs.lever.co/palantir/xyz")
    out = merge_duplicates([a, b, c])
    assert len(out) == 2
    assert out[0].source == "lever" and out[0].terms == "Summer 2027"


def test_duplicates_match_greenhouse_job_numbers():
    from sosuke.filters import merge_duplicates
    a = Job("simplify", "Product Manager Intern", "Cloudflare", "Austin, TX",
            "https://boards.greenhouse.io/cloudflare/jobs/8274790?gh_jid=8274790")
    b = Job("greenhouse", "Product Manager Intern (2027) - Austin, TX", "Cloudflare", "In-Office",
            "https://job-boards.greenhouse.io/cloudflare/jobs/8274790", description="Full text")
    other = Job("greenhouse", "Data Intern", "Pinterest", "Remote", "https://www.pinterestcareers.com/jobs/?gh_jid=1")
    other2 = Job("greenhouse", "PM Intern", "Pinterest", "Remote", "https://www.pinterestcareers.com/jobs/?gh_jid=2")
    out = merge_duplicates([a, b, other, other2])
    assert len(out) == 3 and out[0].source == "greenhouse"
