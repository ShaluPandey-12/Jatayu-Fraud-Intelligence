"""Write a fresh demo upload file:  python scripts/make_sample_csv.py  ->  sample_data/jatayu_sample_upload.csv"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.seed import sample_csv_bytes  # noqa: E402

out = Path(__file__).resolve().parent.parent / "sample_data"
out.mkdir(exist_ok=True)
(out / "jatayu_sample_upload.csv").write_bytes(sample_csv_bytes())
print("written", out / "jatayu_sample_upload.csv")
