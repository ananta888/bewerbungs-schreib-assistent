from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import yaml

try:
    from .common import PUBLISHABLE_STATUSES, load_yaml, validate_candidate
except ImportError:
    from common import PUBLISHABLE_STATUSES, load_yaml, validate_candidate


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-") or "requirement"


_REQUIREMENT = re.compile(
    r"\b(?:must|required|mandatory|zwingend|erforderlich|voraussetzung\w*|"
    r"vorausgesetzt|mindestens|at least)\b",
    re.IGNORECASE,
)
_OPTIONAL = re.compile(
    r"\b(?:nice[ -]to[ -]have|optional|wünschenswert|idealerweise|ideally|von vorteil)\b",
    re.IGNORECASE,
)
_SKILL_INTRO = re.compile(
    r"\b(?:(?P<level>sehr gute|gute|fundiertes?|vertiefte|ausgezeichnete|"
    r"excellent|strong|advanced)\s+)?"
    r"(?:kenntnisse|wissen|erfahrung|skills?|experience|knowledge|proficiency)"
    r"\s+(?:im umgang mit|in|mit|von|als|with|of|as)\s+",
    re.IGNORECASE,
)
_SUFFIX = re.compile(
    r"\s+(?:(?:ist|sind|wird|werden|is|are)\s+)?(?:zwingend\s+)?"
    r"(?:erforderlich|vorausgesetzt|voraussetzung|wünschenswert|von vorteil|"
    r"required|mandatory|optional)$",
    re.IGNORECASE,
)
_QUALIFIER = re.compile(
    r"^((?:(?:mindestens|at least)\s+)?\d+\+?\s*(?:jahre[n]?|years?)|"
    r"durchgängig|kontinuierlich|continuous)\s+",
    re.IGNORECASE,
)
_OR = re.compile(r"\s+(?:oder|or)\s+", re.IGNORECASE)


_PROFILE_SECTION = re.compile(
    r"(?:(?:dein|ihr|euer) profil|(?:deine|ihre|unsere) (?:qualifikationen|anforderungen|stärken)|"
    r"(?:das|was) (?:bringst du mit|du mitbringst|bringen sie mit|sie mitbringen|wir erwarten)|"
    r"anforderungen|qualifikationen|requirements|qualifications|your profile|what you bring):?$",
    re.IGNORECASE,
)
_TASK_SECTION = re.compile(
    r"(?:(?:(?:deine|ihre|unsere) )?(?:aufgaben|tätigkeiten|aufgabengebiet|aufgabenbereich|verantwortlichkeiten)|"
    r"(?:was|das) (?:du machst|sie machen|du tun wirst)|"
    r"(?:(?:your|key|main) )?(?:responsibilities|tasks|duties)|what you will do|what you'll do)",
    re.IGNORECASE,
)
_END_SECTION = re.compile(
    r"^(?:(?:unser|dein|ihr) (?:angebot|vorteile|benefits)|(?:unsere|deine|ihre) (?:leistungen|vorteile|benefits)|"
    r"(?:(?:das|was) )?(?:wir bieten(?: dir| ihnen)?|bieten wir(?: dir| ihnen)?|erwartet dich|dich erwartet)|"
    r"benefits|what we offer|our offer|why join us|perks|kontakt|interessiert|jetzt bewerben|"
    r"bewerbung|über uns|about us|how to apply|ansprechpartner)(?:\s*[:!?–-]|\s*$)",
    re.IGNORECASE,
)


def _topic_parts(text: str) -> list[tuple[list[str], list[str]]]:
    text = text.replace("\x00", " ")
    text = re.sub(
        r"^(?:du bist|sie sind) mit (.+) vertraut$",
        r"Kenntnisse in \1",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"^(du bringst|sie bringen) (.+) mit$", r"\1 \2", text, flags=re.IGNORECASE
    )
    text = re.sub(
        r"^(?:idealerweise\s+)?(?:du bringst|du hast|sie bringen|sie haben|"
        r"verfügst du über|verfügen sie über|du verfügst über|sie verfügen über)\s+"
        r"(?=(?:[\w-]+ ){0,2}(?:kenntnisse|berufserfahrung|erfahrung)\b)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"^(?:praktische|einschlägige) (?=erfahrung mit )",
        "",
        text,
        flags=re.IGNORECASE,
    )
    if re.search(
        r"\b(?:deutsch|englisch|[a-zäöüß]+isch)kenntnisse\b", text, re.IGNORECASE
    ):
        parts = re.split(
            r"\s+(?:und|sowie)\s+(?=(?:\w+ ){0,2}\w+kenntnisse\b)",
            text,
            flags=re.IGNORECASE,
        )
        return [([part], []) for part in parts]
    if re.search(
        r"\bund (?:im |in der |in den |beim |bei der |am )", text, re.IGNORECASE
    ):
        return [([text], [])]
    if not (_SKILL_INTRO.match(text) or _QUALIFIER.match(text)) and (
        re.match(r"^(?:du|sie|you|wir|eine?|einen|idealerweise)\b", text, re.IGNORECASE)
        or re.search(
            r"\b(?:zu \w+|werden|kannst|können|haben|sind|bist|abgeschlossen)$",
            text,
            re.IGNORECASE,
        )
    ):
        return [([text], [])]
    protected: list[str] = []

    def protect(match: re.Match) -> str:
        protected.append(match[0])
        return f"\x00{len(protected) - 1}\x00"

    masked = re.sub(
        r"\([^()]*\)|\[[^\[\]]*\]|\bWort und Schrift\b",
        protect,
        text,
        flags=re.IGNORECASE,
    )
    if "(" in masked or "[" in masked:
        return [([text], [])]
    result = []
    for clause in re.split(
        r";|(?<!-)\s+(?:sowie|und|and|as well as)\s+", masked, flags=re.IGNORECASE
    ):
        parts = [part.strip() for part in clause.split(",") if part.strip()]
        result.append((parts, protected))
    return result


def _topics(text: str) -> list[dict[str, Any]]:
    text = _SUFFIX.sub("", text.strip().rstrip(".!?;"))
    if re.match(r"^(?:du bringst|sie bringen) ", text, re.IGNORECASE):
        text = re.sub(r" mit$", "", text, flags=re.IGNORECASE)
    text = re.sub(r", (von der .+ bis zum .+)$", r" (\1)", text, flags=re.IGNORECASE)
    clauses = re.split(
        r"\s+(?:und|sowie)\s+(?=(?:bist|sind Sie|du bist|du hast|bringst du|"
        r"(?:fundierte|sehr gute|gute|vertiefte) Kenntnisse in)\b)",
        text,
        flags=re.IGNORECASE,
    )
    if len(clauses) > 1:
        return [topic for clause in clauses for topic in _topics(clause)]
    action = re.fullmatch(
        r"(?:(?:du )?bist|sie sind|sind sie) (?:motiviert|bereit|in der Lage),?\s+(.+) zu (\w+)",
        text,
        re.IGNORECASE,
    )
    if action:
        label = f"{action[1]} {action[2]}"
        return [
            {
                "normalized_competency": label,
                "alternatives": [label],
                "qualification": "",
            }
        ]
    examples = re.fullmatch(
        r"(?:(?:du )?bist|sie sind|sind sie) mit (?:modernen )?(.+?) wie (.+) vertraut",
        text,
        re.IGNORECASE,
    )
    if examples:
        names = [
            name for topic in _topics(examples[2]) for name in topic["alternatives"]
        ]
        if names:
            return [
                {
                    "normalized_competency": f"{examples[1]} (z. B. {', '.join(names)})",
                    "alternatives": names,
                    "qualification": "Vertrautheit mit " + examples[1],
                }
            ]
    text = re.sub(r"^bist mit ", "Du bist mit ", text, flags=re.IGNORECASE)
    text = re.sub(
        r"^(?:sie (?:haben|verfügen über)|du (?:hast|verfügst über)|you (?:must have|have)|requirements?:|anforderungen:)\s+",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r",\s+(?=(?:oder|or)\s)", " ", text, flags=re.IGNORECASE)
    text = re.sub(
        r"^(?:nice[ -]to[ -]have|optional|must[ -]have|skills?|kenntnisse|erforderlich)\s*:\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    topics: list[dict[str, Any]] = []
    level = ""
    duration_text = ""
    for parts, protected in _topic_parts(text):
        group_start = len(parts)
        if parts and _OR.search(parts[-1]):
            group_start -= 1
            while group_start > 0 and not (
                _SKILL_INTRO.match(parts[group_start])
                or _QUALIFIER.match(parts[group_start])
                or _OR.search(parts[group_start - 1])
            ):
                group_start -= 1
        options: list[str] = []
        for index, part in enumerate(parts):
            duration = _QUALIFIER.match(part)
            if duration:
                level = ""
                duration_text = duration[1]
                part = re.sub(
                    r"^of\s+", "", part[duration.end() :], flags=re.IGNORECASE
                )
            intro = _SKILL_INTRO.match(part)
            if intro:
                if not duration:
                    duration_text = ""
                level = intro[0].strip().rsplit(" ", 1)[0] if intro["level"] else ""
                part = part[intro.end() :]
            for word in _OR.split(part):
                if word.strip():
                    options.append(
                        re.sub(
                            r"\x00(\d+)\x00",
                            lambda m, values=protected: values[int(m[1])],
                            word.strip(),
                        )
                    )
            if group_start <= index < len(parts) - 1:
                continue
            if options:
                topics.append(
                    {
                        "normalized_competency": " oder ".join(options),
                        "alternatives": options,
                        "qualification": " ".join(filter(None, (duration_text, level))),
                    }
                )
            options = []
    return topics


def analyze_job(job: dict[str, Any]) -> dict[str, Any]:
    description = str(job.get("description", ""))
    responsibilities: list[dict[str, Any]] = []
    known: set[str] = set()
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    in_requirements = False
    in_tasks = False
    outside_profile = False
    segmented = re.sub(
        r"\b(?:z\.\s*b\.|e\.\s*g\.|i\.\s*e\.)",
        lambda m: m[0].replace(".", "·"),
        description,
        flags=re.IGNORECASE,
    )
    for match in re.finditer(r"[^\n!?]+?(?:[.!?](?=\s|$)|(?=\n)|$)", segmented):
        sentence = description[match.start() : match.end()].strip()
        if not sentence:
            continue
        folded = sentence.casefold()
        heading = folded.strip("-–—*•·#_ \t").rstrip(":").rstrip("*_ \t")
        if _PROFILE_SECTION.fullmatch(heading):
            in_requirements = True
            in_tasks = False
            outside_profile = False
            continue
        if _END_SECTION.match(heading) or re.match(
            r"^(?:wir bieten (?:dir|ihnen)|we offer)\b", heading
        ):
            in_requirements = False
            in_tasks = False
            outside_profile = True
            continue
        if _TASK_SECTION.fullmatch(heading):
            in_tasks = True
            in_requirements = False
            outside_profile = False
            continue
        if outside_profile or sentence.endswith(":"):
            continue
        if re.search(
            r"\b(?:kein(?:e|en|er|es)?|nicht erforderlich|not required|no experience)\b",
            folded,
        ):
            continue
        anchor = {
            "source_field": "description",
            "start": match.start() + len(match.group(0)) - len(match.group(0).lstrip()),
            "end": match.start() + len(match.group(0).rstrip()),
            "text": sentence,
        }
        if in_tasks or re.search(
            r"\b(aufgabe|responsibilit|du wirst|you will|zuständig)\w*", folded
        ):
            responsibilities.append(
                {
                    "original_text": sentence,
                    "source_anchor": anchor,
                    "confidence": "explicit",
                }
            )
        if _REQUIREMENT.search(sentence):
            priority = "must_have"
        elif _OPTIONAL.search(sentence):
            priority = "optional"
        elif (
            in_requirements
            or in_tasks
            or re.search(
                r"\b(kenntnisse|experience|erfahrung|skills?|proficiency|knowledge|requirements?|anforderungen)\b",
                folded,
            )
        ):
            priority = "important"
        else:
            continue
        content = sentence.lstrip("-–—*•· \t").strip("*_ \t").rstrip(".!?;")
        if not content:
            continue
        if in_tasks or re.search(
            r"\b(?:verhandlungssicher|fließend|fluent)$|"
            r"\bund (?:der|dem|den|die)\b|\bin (?:der|dem) \w+ und \w+ (?:von|der|des)\b",
            content,
            re.IGNORECASE,
        ):
            topics = [
                {
                    "normalized_competency": content,
                    "alternatives": [content],
                    "qualification": "",
                }
            ]
        else:
            topics = _topics(content)
        for topic in topics:
            key = (
                topic["normalized_competency"].casefold(),
                topic["qualification"].casefold(),
            )
            if key in seen:
                existing = seen[key]
                if priority == "must_have" or (
                    priority == "important" and existing["priority"] == "optional"
                ):
                    existing.update(
                        priority=priority, original_text=sentence, source_anchor=anchor
                    )
                continue
            requirement = {
                **topic,
                "original_text": sentence,
                "priority": priority,
                "category": "explicit_statement",
                "source_field": "description",
                "source_anchor": anchor,
                "inferred": False,
                "confidence": "explicit",
                "user_reviewable": True,
            }
            seen[key] = requirement
            known.update(name.casefold() for name in topic["alternatives"])

    def title_words(value: str) -> list[str]:
        return [
            "ki" if word == "ai" else word
            for word in re.findall(r"\w+", value.casefold())
        ]

    title = title_words(
        re.sub(
            r"\s*[\[(][mwdx/ *-]+[\])]\s*$",
            "",
            str(job.get("title", "")),
            flags=re.IGNORECASE,
        )
    )
    explicit_skills = []
    for index, skill in enumerate(job.get("skills", [])):
        text = str(skill).strip()
        if not text or ("-" in text and title_words(text) == title and len(title) > 1):
            continue
        for topic in _topics(text):
            names = {name.casefold() for name in topic["alternatives"]}
            if names <= known:
                duplicate = seen.pop(
                    (
                        topic["normalized_competency"].casefold(),
                        topic["qualification"].casefold(),
                    ),
                    None,
                )
                if duplicate:
                    explicit_skills.append(
                        {
                            **duplicate,
                            "original_text": text,
                            "source_field": f"skills[{index}]",
                            "category": "technology",
                        }
                    )
                continue
            explicit_skills.append(
                {
                    **topic,
                    "original_text": text,
                    "priority": "important",
                    "category": "technology",
                    "source_field": f"skills[{index}]",
                    "inferred": False,
                    "confidence": "explicit",
                }
            )
            known.update(names)
    requirements = explicit_skills + list(seen.values())
    for index, item in enumerate(requirements, 1):
        item["id"] = f"req-{index}-{_slug(item['normalized_competency'][:48])}"
    source_hash = hashlib.sha256(
        json.dumps(job, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return {
        "contract": "bewerbungs-pipeline",
        "contract_version": "1.0",
        "schema_version": 1,
        "analysis_version": source_hash[:16],
        "source_sha256": source_hash,
        "job": {
            "id": str(job.get("id", "")),
            "title": str(job.get("title", "")),
            "company": str(job.get("company", "")),
            "location": str(job.get("location", "")),
            "source": str(job.get("sourceId", job.get("source", ""))),
            "language": str(job.get("language", "")),
        },
        "requirements": requirements,
        "responsibilities": responsibilities,
        "conditions": {
            "location": {
                "value": str(job.get("location", "")),
                "source_field": "location",
            },
            "employment_type": {
                "value": job.get("employmentType"),
                "source_field": "employmentType",
            },
            "language": {"value": job.get("language"), "source_field": "language"},
        },
        "company_context": [],
        "open_questions": [],
    }


def build_match_matrix(
    job_analysis: dict[str, Any], candidate: dict[str, Any], output_type: str
) -> dict[str, Any]:
    errors = validate_candidate(candidate)
    if errors:
        raise ValueError("Invalid candidate profile: " + "; ".join(errors))
    claims = {
        claim["id"]: claim
        for claim in candidate.get("claims", [])
        if isinstance(claim, dict)
        and claim.get("status") in PUBLISHABLE_STATUSES
        and output_type in claim.get("allowed_outputs", [])
    }
    skill_claims: dict[str, list[str]] = {}
    for skill in candidate.get("skills", []):
        if (
            not isinstance(skill, dict)
            or skill.get("status") not in PUBLISHABLE_STATUSES
        ):
            continue
        names = [
            skill.get("name"),
            skill.get("canonical_name"),
            *skill.get("aliases", []),
        ]
        allowed_ids = [
            claim_id for claim_id in skill.get("claim_ids", []) if claim_id in claims
        ]
        for name in names:
            if name:
                skill_claims.setdefault(str(name).strip().casefold(), []).extend(
                    allowed_ids
                )
    for collection, field in (
        ("experience", "role"),
        ("certifications", "name"),
        ("education", "name"),
        ("languages", "language"),
    ):
        for record in candidate.get(collection, []):
            value = record.get(field)
            if (
                record.get("status") not in PUBLISHABLE_STATUSES
                or not isinstance(value, str)
                or not value.strip()
            ):
                continue
            name = value.strip().casefold()
            pattern = re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)")
            for claim_id in record.get("claim_ids", []):
                if claim_id in claims and pattern.search(
                    claims[claim_id]["statement"].casefold()
                ):
                    skill_claims.setdefault(name, []).append(claim_id)
    contextual: dict[str, list[str]] = {}
    for collection in ("skills", "experience", "projects"):
        for record in candidate.get(collection, []):
            if record.get("status") not in PUBLISHABLE_STATUSES:
                continue
            for cid in record.get("claim_ids", []):
                if cid not in claims:
                    continue
                if collection != "skills" and claims[cid].get("category") in {
                    "skill",
                    "technology",
                    "profile",
                }:
                    continue
                statement = claims[cid]["statement"].casefold()
                if re.search(
                    r"\b(?:kein\w*|nicht|ohne|never|not|no|without)\b", statement
                ):
                    continue
                for token in re.findall(
                    r"(?<![\w+#])[\w]{3,}(?:\+\+|#)?(?![\w+#])", statement
                ):
                    if token not in {
                        "name",
                        "details",
                        "role",
                        "company",
                        "und",
                        "mit",
                        "von",
                        "für",
                        "der",
                        "die",
                        "das",
                    }:
                        contextual.setdefault(token, []).append(cid)
    matches = []
    for requirement in job_analysis.get("requirements", []):
        competency = str(requirement.get("normalized_competency", ""))
        alternatives = requirement.get("alternatives") or [competency]
        matched = [name for name in alternatives if skill_claims.get(name.casefold())]
        evidence = list(
            dict.fromkeys(
                cid for name in matched for cid in skill_claims[name.casefold()]
            )
        )
        qualification = requirement.get("qualification", "")
        classification = "gap"
        if evidence:
            classification = "partial_match" if qualification else "direct_match"
        topic = candidate.get("case_topics", {}).get(requirement.get("id"), {})
        note = ""
        if not evidence:
            for alternative in alternatives:
                key = alternative.casefold()
                if not re.fullmatch(r"[\w+#]+(?:-[\w+#]+)*", key):
                    continue
                prefix = key.split("-")[0]
                ids = contextual.get(prefix, []) if len(prefix) >= 3 else []
                if ids:
                    evidence = list(dict.fromkeys(ids))[:4]
                    classification = "partial_match"
                    note = "Verwandter Profilbeleg. Nur die belegte Tätigkeit verwenden, keine weitere Qualifikation ableiten."
                    break
        if topic.get("output_type") == output_type and topic.get("claim_id") in claims:
            if topic["claim_id"] not in evidence:
                evidence.append(topic["claim_id"])
            if topic.get("mode") == "link":
                classification = "transferable_match"
                note = "Zugeordneter Profilbeleg. Nur den belegten Wortlaut verwenden."
            else:
                classification = "partial_match"
                note = "Eigene Angabe für dieses Dokument. Keine weiteren Kenntnisse oder Zeiträume ableiten."
                if topic.get("mode") == "partial":
                    note += (
                        " Nur Teilerfahrung, keine vollständige Erfüllung behaupten."
                    )
        matches.append(
            {
                "requirement_id": requirement.get("id"),
                "competency": competency,
                "priority": requirement.get("priority", "important"),
                "classification": classification,
                "alternatives": alternatives,
                "matched_skills": matched,
                "qualification": qualification,
                "source_text": requirement.get("source_anchor", {}).get(
                    "text", requirement.get("original_text", competency)
                ),
                "evidence_claim_ids": evidence,
                "supported_wording": [claims[item]["statement"] for item in evidence],
                "forbidden_wording": []
                if evidence
                else [f"Erfahrung mit {competency}"],
                "rationale": note
                or (
                    f"Belegt: {', '.join(matched)}. Offen: {qualification}."
                    if classification == "partial_match"
                    else f"Im Profil belegt: {', '.join(matched)}."
                    if evidence
                    else "Kein freigegebener Profilbeleg für dieses Dokument."
                ),
            }
        )
    coverage: dict[str, dict[str, int]] = {}
    for priority in ("must_have", "important"):
        coverage[priority] = {
            name: 0
            for name in ("direct_match", "transferable_match", "partial_match", "gap")
        }
    for item in matches:
        if item["priority"] in coverage:
            coverage[item["priority"]][item["classification"]] += 1
    return {
        "contract": "bewerbungs-pipeline",
        "contract_version": "1.0",
        "schema_version": 1,
        "job_title": job_analysis.get("job", {}).get("title", ""),
        "matches": matches,
        "coverage": coverage,
        "unresolved_questions": job_analysis.get("open_questions", []),
    }


def validate_match_matrix(
    matrix: dict[str, Any], candidate: dict[str, Any], output_type: str
) -> list[str]:
    """Validate user/agent-reviewed classifications without inventing evidence."""
    allowed_classes = {"direct_match", "transferable_match", "partial_match", "gap"}
    errors: list[str] = []
    candidate_errors = validate_candidate(candidate)
    if candidate_errors:
        return ["candidate: invalid profile"]
    allowed_claims = {
        str(claim["id"])
        for claim in candidate.get("claims", [])
        if isinstance(claim, dict)
        and claim.get("status") in PUBLISHABLE_STATUSES
        and output_type in claim.get("allowed_outputs", [])
    }
    matches = matrix.get("matches")
    if not isinstance(matches, list):
        return ["matches: expected a list"]
    seen: set[str] = set()
    for index, item in enumerate(matches):
        prefix = f"matches[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{prefix}: expected a mapping")
            continue
        requirement_id = item.get("requirement_id")
        if (
            not isinstance(requirement_id, str)
            or not requirement_id.strip()
            or requirement_id in seen
        ):
            errors.append(f"{prefix}: requirement_id fehlt oder ist doppelt")
        elif requirement_id:
            seen.add(requirement_id)
        classification = item.get("classification")
        evidence = item.get("evidence_claim_ids", [])
        if not isinstance(evidence, list) or any(
            not isinstance(claim_id, str) for claim_id in evidence
        ):
            errors.append(f"{prefix}: evidence_claim_ids muss eine String-Liste sein")
            evidence = []
        if classification not in allowed_classes:
            errors.append(f"{prefix}: ungültige classification")
        if classification != "gap" and not evidence:
            errors.append(f"{prefix}: Nicht-Gap benötigt Evidence")
        if classification == "gap" and evidence:
            errors.append(f"{prefix}: Gap darf keine Evidence enthalten")
        unknown = sorted(set(evidence) - allowed_claims)
        if unknown:
            errors.append(f"{prefix}: unzulässige Claim-IDs: {', '.join(unknown)}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evidence-backed job analysis and matching contract"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    analyze = subparsers.add_parser("analyze")
    analyze.add_argument("--job", required=True)
    analyze.add_argument("--output")
    match = subparsers.add_parser("match")
    match.add_argument("--analysis", required=True)
    match.add_argument("--candidate", required=True)
    match.add_argument("--output-type", required=True)
    match.add_argument("--output")
    validate = subparsers.add_parser("validate-match")
    validate.add_argument("--matrix", required=True)
    validate.add_argument("--candidate", required=True)
    validate.add_argument("--output-type", required=True)
    validate.add_argument("--output")
    args = parser.parse_args()
    if args.command == "analyze":
        result = analyze_job(json.loads(Path(args.job).read_text(encoding="utf-8")))
    elif args.command == "match":
        result = build_match_matrix(
            load_yaml(args.analysis), load_yaml(args.candidate), args.output_type
        )
    else:
        errors = validate_match_matrix(
            load_yaml(args.matrix), load_yaml(args.candidate), args.output_type
        )
        result = {"valid": not errors, "errors": errors}
    rendered = yaml.safe_dump(result, allow_unicode=True, sort_keys=False)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
