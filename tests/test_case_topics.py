import unittest
from pathlib import Path

from scripts.match_contract import build_match_matrix
from scripts.profile_contract import case_profile

PROFILE = Path(__file__).parent / "fixtures" / "valid-candidate.yaml"
JOB = {"requirements": [{"id": "req-1-planung", "normalized_competency": "Planung"}]}


class CaseTopicsTest(unittest.TestCase):
    def test_scoped_statement_does_not_imply_full_qualification(self):
        before = PROFILE.read_bytes()
        answer = {
            "requirementId": "req-1-planung",
            "mode": "partial",
            "statement": "Ich habe die Bauleitung bei der Planung unterstützt.",
        }
        candidate = case_profile(PROFILE, [answer], "cover_letter")
        match = build_match_matrix(JOB, candidate, "cover_letter")["matches"][0]
        self.assertEqual(match["classification"], "partial_match")
        self.assertEqual(match["supported_wording"], [answer["statement"]])
        self.assertEqual(
            build_match_matrix(JOB, candidate, "cv")["matches"][0]["classification"],
            "gap",
        )
        self.assertEqual(PROFILE.read_bytes(), before)

    def test_existing_claim_uses_original_wording_only(self):
        answer = {
            "requirementId": "req-1-planung",
            "mode": "link",
            "claimId": "claim-role",
        }
        candidate = case_profile(PROFILE, [answer], "cover_letter")
        match = build_match_matrix(JOB, candidate, "cover_letter")["matches"][0]
        self.assertEqual(match["classification"], "transferable_match")
        self.assertEqual(match["evidence_claim_ids"], ["claim-role"])
        with self.assertRaises(ValueError):
            case_profile(PROFILE, [{**answer, "claimId": "missing"}], "cover_letter")

    def test_cannot_reuse_an_unverified_or_excluded_claim(self):
        for claim_id, output in [
            ("claim-users", "cover_letter"),
            ("claim-coordination", "email"),
        ]:
            with self.assertRaises(ValueError):
                case_profile(
                    PROFILE,
                    [
                        {
                            "mode": "link",
                            "requirementId": "req-1-planung",
                            "claimId": claim_id,
                        }
                    ],
                    output,
                )

    def test_rejects_empty_or_duplicate_answers(self):
        answer = {"requirementId": "req-1-planung", "mode": "add", "statement": "  "}
        with self.assertRaises(ValueError):
            case_profile(PROFILE, [answer], "cover_letter")
        answer["statement"] = "Eigene Angabe."
        with self.assertRaises(ValueError):
            case_profile(PROFILE, [answer, answer], "cover_letter")
