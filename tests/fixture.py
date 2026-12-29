"""A made-up person used by the tests."""
import os
import shutil
import tempfile

from bot import config, db

HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = {
    "first_name": "Alex", "last_name": "Sample", "email": "alex.sample@example.com", "phone": "+923001234567",
    "address": "House 1, Example Block", "city": "Lahore", "postal_code": "54000", "country": "Pakistan",
    "dob": "1993-01-10", "nationality": "Pakistani", "gender": "male",
    "linkedin": "https://www.linkedin.com/in/alex-sample", "github": "https://github.com/alex-sample", "website": "",
    "current_title": "Senior .NET Full Stack Developer", "salary": "65000", "salary_currency": "EUR",
    "start_date": "2027-02-01", "notice_period": "30 days", "total_years": 8,
    "has_degree": True, "degree": "Bachelor of Science in Computer Science",
    "work_permit": False, "needs_sponsorship": True, "eu_citizen": False, "willing_to_relocate": True, "onsite_ok": True,
    "heard_from": "LinkedIn", "languages": {"german": "A1", "english": "C2"},
    "cv_path": "files/Alex_Sample_CV.pdf", "cover_letter_path": "files/Alex_Sample_Cover_Letter.pdf",
}
SKILLS = {"C#": 8, ".NET": 8, "ASP.NET": 8, "Angular": 6, "TypeScript": 6, "JavaScript": 8, "SQL Server": 8, "Azure": 5,
          "Microservices": 5, "Blazor": 2, "Visual Studio": 8}


def setup():
    d = tempfile.mkdtemp(prefix="jobbot_test_")
    db.use_dir(d)
    config.ensure_defaults()
    for f in os.listdir(os.path.join(HERE, "files")):
        shutil.copy(os.path.join(HERE, "files", f), os.path.join(d, "files", f))
    db.set_setting("profile", PROFILE)
    db.set_setting("skills", SKILLS)
    return d
