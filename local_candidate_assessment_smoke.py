import os
from getpass import getpass

from candidate_applications import CandidateAnswer
from candidate_assessment import calculate_framework_score

from candidate_assessment_generator import (
    generate_candidate_assessment,
)

from competency_framework import CompetencyFramework
from screening_questionnaire import ScreeningQuestionnaire


os.environ["CANDIDATE_ASSESSMENT_AI_ENABLED"] = "true"

if not os.getenv("OPENAI_API_KEY"):
    os.environ["OPENAI_API_KEY"] = getpass(
        "OpenAI API key: "
    )

if not os.getenv("OPENAI_MODEL"):
    os.environ["OPENAI_MODEL"] = input(
        "Enter your previously verified OpenAI model ID: "
    ).strip()


framework = CompetencyFramework(
    competencies=[
        {
            "name": "Python",
            "description": "Analyse business data using Python.",
            "weight": 60,
        },
        {
            "name": "SQL",
            "description": "Query and analyse relational data.",
            "weight": 40,
        },
    ]
)


questionnaire = ScreeningQuestionnaire(
    questions=[
        {
            "competency_name": "Python",
            "question": "Describe a Python analytics project.",
            "evaluation_guidance": (
                "Look for data cleaning, validation "
                "and measurable business outcomes."
            ),
        },
        {
            "competency_name": "SQL",
            "question": "Describe a SQL analytics project.",
            "evaluation_guidance": (
                "Look for queries, joins and aggregations."
            ),
        },
    ]
)


answers = [
    CandidateAnswer(
        question_id=1,
        answer=(
            "I cleaned 50,000 synthetic sales records "
            "using Pandas, removed duplicates, validated "
            "missing values and automated monthly reports."
        ),
    ),
    CandidateAnswer(
        question_id=2,
        answer="I cannot provide a specific example in this response.",
    ),
]


cv_text = (
    "Synthetic candidate profile. "
    "Developed Python data cleaning and reporting pipelines "
    "using Pandas and NumPy."
)


assessment = generate_candidate_assessment(
    framework,
    questionnaire,
    answers,
    cv_text,
)


scores = {
    item.competency_name: item.score
    for item in assessment.competencies
}


for item in assessment.competencies:

    print("\nCompetency:", item.competency_name)
    print("Score:", item.score)
    print("Rationale:", item.rationale)

    print("Evidence:")
    for evidence in item.evidence:
        print("-", evidence.source, evidence.quote)

    print("Missing evidence:", item.missing_evidence)


print("\nWeighted result:")
print(calculate_framework_score(framework, scores))
print("SQL correctly left unscored:", scores["SQL"] is None)