# pyhangeul

HWP 5.0 / HWPX 문서를 읽고 쓰는 순수 Python 라이브러리 (개발 중).

```python
import pyhangeul

pyhangeul.detect_format("보고서.hwp")   # Format.HWP5 — 확장자가 아니라 내용으로 판별
print(pyhangeul.extract_text("보고서.hwpx"))

doc = pyhangeul.open("보고서.hwp")       # .hwp / .hwpx 모두 같은 API
for p in doc.paragraphs:
    for r in p.runs:
        print(r.text, r.char_format.bold, r.char_format.size_pt, r.char_format.font)
for t in doc.tables:
    print(t.rows, t.cols, t.cell(0, 0).text)
```

- 지원 포맷: HWP 5.0, HWPX. HWP 3.x, HWPML(.hml), 배포용·암호 문서는 아직 지원하지 않는다(`UnsupportedFileError`).
- 의존성: lxml (Python ≥ 3.13).

개발 자료는 [docs/](docs/README.md), 기여 방법은 [CONTRIBUTING.md](CONTRIBUTING.md)에 있다.
