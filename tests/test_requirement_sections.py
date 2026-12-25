import unittest

from scripts.match_contract import analyze_job


def topics(text, skills=None):
    return analyze_job({"description": text, "skills": skills or []})["requirements"]


class RequirementSectionsTest(unittest.TestCase):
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
