from sosuke.matcher import band, must_have_flags, score_jobs
from sosuke.models import Job
from sosuke.profile import Preferences
from sosuke.resume import extract_text, parse_facts

RESUME = """Jane Doe
Education
University of Colorado Boulder, B.S. Business Analytics, Expected May 2028
Experience
Product Intern, Tiny Co — built SQL and Excel dashboards in Tableau, ran A/B testing, wrote user stories in Jira.
Skills: SQL, Excel, Tableau, Python, Jira, Agile
"""


def job(title, desc, location_group="home"):
    j = Job("t", title, "Acme", "Denver, CO", "u", description=desc, posted="2026-11-19")
    j.location_group = location_group
    return j


def test_parse_facts_reads_only_the_resume():
    f = parse_facts(RESUME)
    assert {"sql", "excel", "tableau", "python", "jira", "agile", "a/b testing"} <= set(f.skills)
    assert "java" not in f.skills and "kubernetes" not in f.skills
    assert f.grad_year == 2028 and f.degree_level == "bachelor"


def test_extract_text_plain_and_docx():
    import io

    import docx

    assert "Jane" in extract_text("r.txt", RESUME.encode())
    d = docx.Document(); d.add_paragraph("Jane Doe SQL"); buf = io.BytesIO(); d.save(buf)
    assert "SQL" in extract_text("r.docx", buf.getvalue())


def test_good_match_beats_poor_match():
    prefs = Preferences(skills=parse_facts(RESUME).skills, grad_year=2028)
    good = job("Product Analyst Intern", "Use SQL, Excel and Tableau to build dashboards; run A/B testing with product.")
    poor = job("Data Engineering Intern", "Build pipelines in Scala, Spark, Kubernetes and Kafka on AWS.")
    s = score_jobs([good, poor], RESUME, prefs)
    assert s[good.id].score > s[poor.id].score + 15
    assert "sql" in s[good.id].matched and "spark" in s[poor.id].missing


def test_must_have_flags():
    prefs = Preferences(grad_year=2028)
    assert must_have_flags("Open to PhD students in statistics.", prefs) == ["Asks for PhD students"]
    assert must_have_flags("Must be graduating in December 2026 or May 2027.", prefs) == ["Wants 2026/2027 graduates"]
    assert must_have_flags("Graduating between 2027 and 2029.", prefs) == []


def test_no_resume_means_no_scores_and_bands():
    assert score_jobs([job("PM Intern", "")], "", Preferences()) == {}
    assert band(85) == "Strong fit" and band(40) == "Stretch"
