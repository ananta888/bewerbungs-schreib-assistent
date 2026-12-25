import unittest
from pathlib import Path

from scripts.common import load_yaml
from scripts.match_contract import analyze_job, build_match_matrix


def topics(text, skills=None):
    return analyze_job({"description": text, "skills": skills or []})["requirements"]


class RequirementSectionsTest(unittest.TestCase):
    def test_connected_clauses_stay_intact_and_examples_are_alternatives(self):
        items = topics(
            "Dein Profil\n"
            "Du hast Erfahrung mit Wartung und bist motiviert, Anlagen, insbesondere Pumpen, zu betreiben.\n"
            "Du bringst praktische Erfahrung mit A oder B (C) mit und bist mit modernen Verfahren wie X, Y und Z vertraut.\n"
            "Du bringst Berufserfahrung in der Planung und im Betrieb sowie fundierte Kenntnisse in Holz und Metall mit."
        )
        self.assertEqual(
            [x["normalized_competency"] for x in items],
            [
                "Wartung",
                "Anlagen, insbesondere Pumpen, betreiben",
                "A oder B (C)",
                "Verfahren (z. B. X, Y, Z)",
                "Berufserfahrung in der Planung und im Betrieb",
                "Holz",
                "Metall",
            ],
        )
        self.assertEqual(items[3]["alternatives"], ["X", "Y", "Z"])
        self.assertIn("wie X, Y und Z", items[3]["source_anchor"]["text"])
        self.assertEqual(items[-1]["qualification"], "fundierte Kenntnisse")

    def test_compound_and_detail_evidence_is_scoped_and_conservative(self):
        candidate = load_yaml(Path(__file__).parent / "fixtures/valid-candidate.yaml")
        skill = candidate["skills"][0]
        skill["name"] = "XYZ-Kontextsystem"
        claim = next(c for c in candidate["claims"] if c["id"] == skill["claim_ids"][0])
        claim["statement"] = "XYZ-Kontextsystem"
        claim["allowed_outputs"] = ["cv"]
        analysis = analyze_job({"skills": ["XYZ", "XY", "XYZ-Architekturen"]})
        matches = build_match_matrix(analysis, candidate, "cv")["matches"]
        self.assertEqual(
            [m["classification"] for m in matches],
            ["partial_match", "gap", "partial_match"],
        )
        self.assertEqual(matches[0]["evidence_claim_ids"], [claim["id"]])
        self.assertTrue(
            all(
                m["classification"] == "gap"
                for m in build_match_matrix(analysis, candidate, "email")["matches"]
            )
        )
        skill["status"] = "unverified"
        self.assertTrue(
            all(
                m["classification"] == "gap"
                for m in build_match_matrix(analysis, candidate, "cv")["matches"]
            )
        )

    def test_portal_title_tags_and_proficiency_are_distinct(self):
        job = {
            "title": "AI Engineer (m/w/d)",
            "description": "Dein Profil\nFundiertes Wissen in Generative AI und Statistik.",
            "skills": ["ki-engineer", "Planung"],
        }
        items = analyze_job(job)["requirements"]
        self.assertEqual(
            [x["normalized_competency"] for x in items],
            ["Planung", "Generative AI", "Statistik"],
        )
        self.assertEqual(items[1]["qualification"], "Fundiertes Wissen")

    def test_markdown_sections_resume_after_employer_intro_and_keep_task_anchors(self):
        description = (
            "Über uns\nEin kleines Team mit langjähriger Erfahrung.\n"
            "**Deine Aufgaben:**\n• Planung und Durchführung von Schulungen\n"
            "• Beratung von Kundinnen und Kunden\n"
            "### __Deine Qualifikationen__:\n• Erfahrung mit Erwachsenenbildung\n"
            "• Deutsch und Englisch verhandlungssicher\n"
            "• Erfahrung in der Planung und Umsetzung von Projekten\n"
            "• Freude am Kontakt und der Beratung\n"
            "**Unser Angebot:**\n• Fortbildung und Urlaub\nKontakt\nInteressiert?"
        )
        analysis = analyze_job({"description": description, "skills": ["portal-tag"]})
        items = analysis["requirements"]
        self.assertEqual(
            [x["normalized_competency"] for x in items],
            [
                "portal-tag",
                "Planung und Durchführung von Schulungen",
                "Beratung von Kundinnen und Kunden",
                "Erwachsenenbildung",
                "Deutsch und Englisch verhandlungssicher",
                "Erfahrung in der Planung und Umsetzung von Projekten",
                "Freude am Kontakt und der Beratung",
            ],
        )
        self.assertEqual(len(analysis["responsibilities"]), 2)
        for item in items[1:]:
            anchor = item["source_anchor"]
            self.assertEqual(
                description[anchor["start"] : anchor["end"]], anchor["text"]
            )

    def test_english_sections_and_markdown_bullets(self):
        items = topics(
            "About us\nCompany profile\n## **Your responsibilities**\n"
            "- **Prepare monthly reports**\n**Qualifications:**\n- Attention to detail\n"
            "**What we offer**\n- Unlimited holidays"
        )
        self.assertEqual(
            [x["normalized_competency"] for x in items],
            ["Prepare monthly reports", "Attention to detail"],
        )

    def test_requirements_end_before_benefits_and_contacts(self):
        items = topics(
            "Dein Profil\n"
            "Du bringst fundierte Kenntnisse in Python, SQL und Agentic Coding mit.\n"
            "LLMOps (Prompt-Management, Evaluation, Guardrails und Observability).\n"
            "Du kommunizierst klar und überzeugend.\n"
            "Unser Angebot\nProfitiere von 30 Tagen Urlaub und einem Gehaltskonto.\n"
            "Du erhältst Erfahrung im Ausland. Interessiert?"
        )
        self.assertEqual(
            [x["normalized_competency"] for x in items],
            [
                "Python",
                "SQL",
                "Agentic Coding",
                "LLMOps (Prompt-Management, Evaluation, Guardrails und Observability)",
                "Du kommunizierst klar und überzeugend",
            ],
        )
        self.assertEqual(items[1]["qualification"], "fundierte Kenntnisse")

    def test_keep_languages_and_coordinated_tasks_intact(self):
        items = topics(
            "Das bringst du mit:\n"
            "Du weißt, wie Anlagen entwickelt, betrieben und verbessert werden.\n"
            "Fließende Deutschkenntnisse in Wort und Schrift (C1) und gute Englischkenntnisse (B2).\n"
            "Idealerweise verfügst Du über Erfahrung mit Schweißverfahren.\n"
            "Das bieten wir dir\nGute Kenntnisse im Team sind uns wichtig."
        )
        self.assertEqual(len(items), 4)
        self.assertIn("betrieben und verbessert", items[0]["normalized_competency"])
        self.assertIn("Wort und Schrift (C1)", items[1]["normalized_competency"])
        self.assertEqual(items[-1]["priority"], "optional")

    def test_subheadings_and_structured_lists_work_outside_software(self):
        items = topics(
            "Ihre Qualifikationen:\n"
            "Erfahrung mit Schalungsbau, Betonbau und Mauerwerk.\n"
            "Unser Angebot: Fortbildungen und Rabatte.\n"
            "Requirements:\nKnowledge of payroll and accounting.\n"
            "What we offer\nExperience our company culture."
        )
        self.assertEqual(
            [x["normalized_competency"] for x in items],
            ["Schalungsbau", "Betonbau", "Mauerwerk", "payroll", "accounting"],
        )
