"""Public posting links from the reference list. Availability is unverified."""
from .expand import fts_terms, text_has


POSTINGS = [
    {
        "title": "Software Engineering Intern, two-month track",
        "company": "Elip AI",
        "url": "https://app.tryelip.ai/jobs/NhK81",
        "text": "Software engineering internship for 2 months. Apply by 2026-12-05."
    },
    {
        "title": "Speech AI/ML Engineer Internship",
        "company": "Dhamma Labs",
        "url": "https://www.insiderone.in/jobs/ai-engineer-internship-at-dhamma-labs-remote-0fffd412-4f55-41e1-aeae-a08023607260",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "AI And Machine Learning Intern Small Models",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/ai-and-machine-learning-intern-small-models-at-insiderone-ai-remote-97725435-217e-45db-a51a-a6a687a4319a",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Computer Science Summer Research Fellowship",
        "company": "ETH Zurich",
        "url": "https://inf.ethz.ch/studies/summer-research-fellowship/how-to-apply.html",
        "text": "On-site research fellowship in Switzerland for 2 months. Apply by 2026-12-16.",
        "opens_at": "2026-11-01"
    },
    {
        "title": "AI And Machine Learning Intern Scam Detection",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/ai-and-machine-learning-intern-scam-detection-at-insiderone-ai-remote-06e7171c-45ed-4ad9-8d13-dbc2add6d8e4",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "LLM Application Developer Intern",
        "company": "HyperQuark",
        "url": "https://www.insiderone.in/jobs/llm-application-developer-intern-at-hyperquark-intelligence-labs-remote-47cfe6ae-4b09-4ae8-8f9f-5b55480f5609",
        "text": "Remote, open to candidates in India. Full-time internship for 6 months."
    },
    {
        "title": "AI For Healthcare Research Intern",
        "company": "HyperQuark",
        "url": "https://www.insiderone.in/jobs/ai-for-healthcare-research-intern-at-hyperquark-intelligence-labs-remote-4aca67a2-9ae2-4139-b171-10c764b8ddf4",
        "text": "Remote, open to candidates in India. Full-time internship for 6 months."
    },
    {
        "title": "Neuroscience Inspired AI Intern",
        "company": "HyperQuark",
        "url": "https://www.insiderone.in/jobs/neuroscience-inspired-ai-intern-at-hyperquark-intelligence-labs-remote-41e285e5-503a-4bff-a420-2588e81cac06",
        "text": "Remote, open to candidates in India. Full-time internship for 6 months."
    },
    {
        "title": "Computer Vision Intern",
        "company": "Priberry",
        "url": "https://www.insiderone.in/jobs/computer-vision-intern-at-priberry-remote-33971793-5076-47a3-8ce5-d4ca42cacd57",
        "text": "Remote, open to candidates in India. Full-time internship for 6 months."
    },
    {
        "title": "Computer Vision Research Intern",
        "company": "HyperQuark",
        "url": "https://www.insiderone.in/jobs/computer-vision-research-intern-at-hyperquark-intelligence-labs-remote-1eb0cc52-f570-45d6-8d25-fd09e18c3b1e",
        "text": "Remote, open to candidates in India. Full-time internship for 6 months."
    },
    {
        "title": "Backend Tooling Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/backend-tooling-intern-at-insiderone-ai-remote-fc02fbf1-7365-4f19-a22c-74d727aed4bd",
        "text": "Remote, open to candidates in India. Full-time internship for 6 months."
    },
    {
        "title": "Python Backend Associate Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/python-backend-associate-intern-at-insiderone-ai-remote-ed80d701-ce78-4688-a940-baf624162f31",
        "text": "Remote, open to candidates in India. Full-time internship for 6 months."
    },
    {
        "title": "Summer Scholars Research Program",
        "company": "Stowers Institute",
        "url": "https://www.stowers.org/gradschool/summer-scholars",
        "text": ""
    },
    {
        "title": "openlab Summer Student Programme 2027",
        "company": "CERN",
        "url": "https://careers.cern/jobs/cern-openlab-summer-student-programme-2027/",
        "text": ""
    },
    {
        "title": "Summer Student Programme (2026 URL; verify cycle)",
        "company": "CERN",
        "url": "https://careers.cern/jobs/cern-summer-student-programme-2026-member-and-non-member-state/",
        "text": ""
    },
    {
        "title": "Amgen Scholars Research Program",
        "company": "University of Tokyo",
        "url": "https://www.u-tokyo.ac.jp/en/prospective-students/amgen_program.html",
        "text": ""
    },
    {
        "title": "Amgen Scholars Research Program",
        "company": "NUS",
        "url": "https://www.dbs.nus.edu.sg/outreach/amgen-scholars-program/",
        "text": ""
    },
    {
        "title": "Visiting Student Research Program",
        "company": "KAUST",
        "url": "https://admissions.kaust.edu.sa/study/internships",
        "text": ""
    },
    {
        "title": "Egocentric Video Understanding Research Internship",
        "company": "KAUST",
        "url": "https://admissions.kaust.edu.sa/internship/search/egocentric-video-understanding",
        "text": ""
    },
    {
        "title": "Scientific Research Internships",
        "company": "ISTA",
        "url": "https://phd.ista.ac.at/scientific-internships/",
        "text": ""
    },
    {
        "title": "AI Engineer Intern",
        "company": "HyperQuark",
        "url": "https://www.insiderone.in/jobs/ai-engineer-intern-at-hyperquark-intelligence-labs-remote-1a2b881b-6804-41fe-946b-0bab192bf379",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "AI Interpretability Research Intern",
        "company": "HyperQuark",
        "url": "https://www.insiderone.in/jobs/ai-interpretability-research-intern-at-hyperquark-intelligence-labs-remote-1ff20a46-edae-42ea-a536-9f7b618e2cfe",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Mlops Engineer Intern",
        "company": "HyperQuark",
        "url": "https://www.insiderone.in/jobs/mlops-engineer-intern-at-hyperquark-intelligence-labs-remote-8e7033ca-169a-49ed-a350-b7f7be85a751",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Fraud Detection ML Intern",
        "company": "TISH Labs",
        "url": "https://www.insiderone.in/jobs/fraud-detection-ml-intern-at-tish-labs-remote-c0df4b09-1a8b-48a3-a87e-22eb1ef69419",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Backend Developer Intern",
        "company": "TISH Labs",
        "url": "https://www.insiderone.in/jobs/backend-developer-intern-at-tish-labs-remote-d03f2ed0-7aae-4a02-a7ce-b52f070f65db",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Python Systems Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/python-systems-intern-at-insiderone-ai-remote-7a40530d-0be5-4413-ba16-4f391bdf1a30",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Python Backend Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/python-backend-intern-at-insiderone-ai-remote-4254e131-6f8b-4430-87f4-16b123c3f1fd",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Backend Systems Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/backend-systems-intern-at-insiderone-ai-remote-0f1da710-1716-48f0-87a2-38cc2e0e67c7",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Internal Tools Developer Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/internal-tools-developer-intern-at-insiderone-ai-remote-2e450b8c-b32a-45c5-b2ed-2d075b45d9b2",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Python Backend Specialist Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/python-backend-specialist-intern-at-insiderone-ai-remote-a3c45249-a1c0-43ed-9675-014ab8718cd8",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Python Backend Contributor Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/python-backend-contributor-intern-at-insiderone-ai-remote-2e2ab538-a6e9-4a01-ae13-deb4bdd0e2af",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Machine Learning Engineer Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/machine-learning-engineer-intern-at-insiderone-ai-remote-f91f7600-750e-4fa0-90ca-ac399f3c5681",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Backend Developer Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/backend-developer-intern-at-insiderone-ai-remote-9e544a9b-8d2b-4137-bec5-9e1b1495cd48",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "AI Research Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/ai-research-intern-at-insiderone-ai-remote-8f0c366c-230c-4b94-9a14-0d94030c00ac",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "AI Automation Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/ai-automation-intern-at-insiderone-ai-remote-f24feeab-380f-4d8a-9483-2f50953bc1d6",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "AI ML Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/ai-ml-intern-at-insiderone-ai-remote-e8c5e79f-7986-4c85-99b2-d6c71bd243ed",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "AI Specialist Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/ai-specialist-intern-at-insiderone-ai-remote-d98fdbc5-7462-44e1-a07c-4c9e2b343f7b",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "AI Assistant Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/ai-assistant-intern-at-insiderone-ai-remote-4c411c90-35d2-4cd6-b48b-578e17743c3e",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Workflow Automation Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/workflow-automation-intern-at-insiderone-ai-remote-1ad4afe9-ca78-4bd9-851b-32a35e24bf3d",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Task Automation Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/task-automation-intern-at-insiderone-ai-remote-dfccd277-40d2-4bef-84dc-aa1b50ac8b77",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "AI Model Research Assistant Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/ai-model-research-assistant-intern-at-insiderone-ai-remote-db8c5eea-f72e-4ab8-b018-c764a31741c3",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Python Developer Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/python-developer-intern-at-insiderone-ai-kolkata-7cb0d99e-dff9-4d1d-abed-596a9c45829a",
        "text": "On-site in Kolkata, India."
    },
    {
        "title": "Intelligence Systems Researcher Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/intelligence-systems-researcher-intern-at-insiderone-ai-remote-ee55d335-af52-4cc2-b10b-96a806860aaa",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Intelligent Process Developer Intern",
        "company": "insiderOne AI",
        "url": "https://www.insiderone.in/jobs/intelligent-process-developer-intern-at-insiderone-ai-remote-ebaa85bb-427a-4ca0-9739-25830f316cb2",
        "text": "Remote, open to candidates in India."
    },
    {
        "title": "Software Development Engineer Intern, May 2027",
        "company": "Amazon",
        "url": "https://www.amazon.jobs/en/jobs/10513277/software-development-engineer-intern-may-2027-2-month-amazon-university-talent-acquisition",
        "text": ""
    },
    {
        "title": "UTRIP Summer Research Internship",
        "company": "University of Tokyo",
        "url": "https://www.s.u-tokyo.ac.jp/en/utrip/apply-now/",
        "text": ""
    },
    {
        "title": "Computational Neuroscience Internship",
        "company": "Flatiron Institute",
        "url": "https://apply.interfolio.com/197030",
        "text": ""
    },
    {
        "title": "Summer Undergraduate Research Fellowship",
        "company": "Rockefeller University",
        "url": "https://www.rockefeller.edu/education-and-training/surf/application-information/",
        "text": ""
    },
    {
        "title": "AI/ML Research Intern",
        "company": "Bodhan AI",
        "url": "https://www.carrerlift.in/jobs/bodhan-ai-ai-ml-research-intern-ppo-chennai-remote-a5186ed5",
        "text": ""
    },
    {
        "title": "Gatsby Research Internship",
        "company": "UCL Gatsby",
        "url": "https://www.ucl.ac.uk/life-sciences/gatsby/study-and-work/vacancies",
        "text": "",
        "opens_at": "2026-12-14"
    },
    {
        "title": "Taiwan International Internship Program",
        "company": "Academia Sinica",
        "url": "https://tigp.sinica.edu.tw/pages/3127",
        "text": "",
        "opens_at": "2026-12-15"
    },
    {
        "title": "International Summer Research Programme",
        "company": "Aalto University",
        "url": "https://www.aalto.fi/en/aalto-university-science-institute-asci/aalto-university-science-institute-international-summer-research-programme",
        "text": "",
        "opens_at": "2027-01-07"
    }
]


class ReferenceJobs:
    name = "Reference list"

    def search(self, keywords):
        terms = [item for keyword in keywords if (item := fts_terms(keyword))]
        return [
            {**row, "source": self.name, "reference_lead": True}
            for row in POSTINGS
            if not terms or any(text_has(f"{row['title']} {row['company']} {row['text']}".lower(), term)
                                for term in terms)
        ]
