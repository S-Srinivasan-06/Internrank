"""Build the synthetic résumé samples in eval/resume/samples/ (fictional person, no real data).

    python -m eval.resume.make_samples

- sample_split.pdf: a hand-written PDF whose surname is drawn as two kerned pieces ("VER" / "MA"), so both text
  extractors read "VER MA", plus dates in a right-hand column (as many résumé templates do).
- sample_docx.docx: different heading names (Academic Background, Internship Experience, Tech Stack, Awards).
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).parent / "samples"


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf_bytes(items: list[tuple[float, float, str | list]], size: int = 10) -> bytes:
    """items: (x, y, text) or (x, y, [str, kern, str, ...]) drawn with Helvetica. Minimal valid single-page PDF."""
    ops = []
    for x, y, t in items:
        if isinstance(t, list):
            arr = " ".join(f"({_esc(p)})" if isinstance(p, str) else str(p) for p in t)
            ops.append(f"BT /F1 {size} Tf {x} {y} Td [{arr}] TJ ET")
        else:
            ops.append(f"BT /F1 {size} Tf {x} {y} Td ({_esc(t)}) Tj ET")
    stream = "\n".join(ops).encode("latin-1")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


SPLIT_LINES = [
    (72, 740, ["ASHA VER", -600, "MA"]),
    (72, 724, "asha.verma@example.com | +91 90000 00000 | Pune, India | GitHub"),
    (72, 700, "EDUCATION"),
    (72, 684, "Example Institute of Technology, Pune"), (470, 684, "2025 - 2029"),
    (72, 670, "B.Tech in Electronics and Computer Engineering, CGPA 8.9"),
    (72, 646, "EXPERIENCE"),
    (72, 630, "Data Intern, Sample Analytics Pvt Ltd"), (470, 630, "May 2026 - Jul 2026"),
    (72, 616, "- Built dashboards in Tableau and cleaned data with pandas and SQL."),
    (72, 592, "PROJECTS"),
    (72, 576, "Leaf disease classifier | PyTorch, OpenCV"),
    (72, 562, "- Fine-tuned a small CNN on 4,000 labelled images."),
    (72, 538, "SKILLS"),
    (72, 522, "Languages: Python, C++, SQL"),
    (72, 508, "Tools: pytorch, scikit learn, Pandas, numpy, Git, Docker"),
    (72, 484, "CERTIFICATIONS"),
    (72, 468, "- Machine Learning Specialization, 2025"),
]


def docx_bytes() -> bytes:
    import io

    import docx
    d = docx.Document()
    for text, style in [
        ("Ravi Kumar", "Title"), ("ravi.kumar@example.org · +91 98000 11111 · LinkedIn", None),
        ("Academic Background", "Heading 1"),
        ("Bachelor of Technology, Computer Science, Sample University, Expected May 2027", None),
        ("Internship Experience", "Heading 1"),
        ("Backend Intern, Demo Fintech (Jan 2026 - Apr 2026): FastAPI services on AWS, Postgres, Redis.", None),
        ("Tech Stack", "Heading 1"),
        ("Go • Node.js • TypeScript • Kubernetes • ReactJS • PostgreSQL", None),
        ("Awards", "Heading 1"), ("Finalist, Sample Hackathon 2025", None),
    ]:
        d.add_paragraph(text, style=style) if style else d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


LABELS = {
    "_note": "Synthetic, fictional people. Labels written with the samples.",
    "sample_split.pdf": {
        "sections": ["contact", "education", "experience", "projects", "skills", "certifications"],
        "education": {"degree": "B.Tech", "institution": "Example Institute of Technology", "grad_year": 2029},
        "contact": {"email": True, "phone": True},
        "skills": ["Python", "C++", "SQL", "PyTorch", "scikit-learn", "pandas", "NumPy", "Git", "Docker"]},
    "sample_docx.docx": {
        "sections": ["contact", "education", "experience", "skills", "achievements"],
        "education": {"degree": "Bachelor's", "institution": "Sample University", "grad_year": 2027},
        "contact": {"email": True, "phone": True},
        "skills": ["Go", "Node.js", "TypeScript", "Kubernetes", "React", "PostgreSQL"]},
}


def main():
    HERE.mkdir(exist_ok=True)
    (HERE / "sample_split.pdf").write_bytes(pdf_bytes(SPLIT_LINES))
    (HERE / "sample_docx.docx").write_bytes(docx_bytes())
    (HERE / "labels.json").write_text(json.dumps(LABELS, indent=2), encoding="utf-8")
    print("wrote", ", ".join(p.name for p in HERE.iterdir()))


if __name__ == "__main__":
    main()
