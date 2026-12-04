# نتائج الاختبارات الفعلية وتدقيق الجودة (`TEST_RESULTS.md`)

يوثق هذا التقرير التشغيل الفعلي المستقل لمجموعة الاختبارات داخل بيئة معزولة آمنة بالكامل (`C:\Users\info\.gemini\antigravity\brain\7282ff76-6e2d-4d29-a7e4-ca3996cbebe7\scratch\isolated_test_run`) دون تعديل أي ملف في شجرة المشروع.

---

## 1. بيئة التشغيل وإصدارات الأدوات الفعلية

| العنصر | القيمة الفعلية المسجلة |
|---|---|
| **نظام التشغيل** | `Windows-10-10.0.19045-SP0` (`AMD64`) |
| **مفسر بايثون** | `Python 3.15.2` (`D:\NourAI\.venv\Scripts\python.exe` — MSC v.1951 64-bit) |
| **إصدار `pytest`** | `pytest 9.2.0` (`pluggy-1.7.0`, `cov-7.1.0`) |
| **إصدار `PyTorch` و`NumPy`** | `torch 2.15.0+cpu` (`CUDA available: False`)، `numpy 2.5.4` |
| **إصدار `SQLite`** | `3.53.4` |
| **إصدار `Node.js` و`npm`** | `Node.js v26.13.0`، `npm.cmd 11.20.0` (تم استخدام `node --check` لفحص تركيب JavaScript في `ui/index.html`) |
| **أدوات غير مثبتة في النظام** | `docker` (غير مثبت)، `psql` (غير مثبت)، `pytest` غير مثبت في بايثون العام `C:\Python315` لكنه متاح في البيئة الافتراضية للمشروع |

---

## 2. الإحصائيات الدقيقة لتشغيل الاختبارات الفعلي

| المقياس | القيمة المسجلة |
|---|---:|
| **عدد ملفات الاختبار** | `51` ملفاً تحت `tests/` |
| **إجمالي الاختبارات المجمّعة (`Collected`)** | **`262`** |
| **الاختبارات الناجحة (`Passed`)** | **`250`** (`95.42%`) |
| **الاختبارات الفاشلة (`Failed`)** | **`11`** (`4.20%`) |
| **الاختبارات المتجاوزة (`Skipped`)** | **`1`** (`0.38%`) |
| **مدة التشغيل الكلية** | **`45.18` ثانية** |
| **رمز الخروج (`Exit Code`)** | **`1` (فشل)** |

---

## 3. السجل الكامل للاختبارات الفاشلة الـ 11 وأسباب فشلها الجذرية

تشترك جميع الإخفاقات الـ 11 في سبب هندسي خطير واحد: **اعتماد الاختبارات على ملفات بيانات وقواعد بيانات `SQLite` مستثناة في `.gitignore` وغير موجودة في المستودع النظيف** (`data/processed/phase10_3/`, `data/metadata/*.sqlite3`, `data/raw/*`, `reports/phase10/final_closure_v3/reviewed_splits/`):

| # | الاختبار الفاشل | نوع الخطأ المسجل | السبب الجذري الدقيق |
|---:|---|---|---|
| 1 | `tests/test_phase10_5_wto_adapter.py::test_real_wto_archive_plan_and_streaming_verification` | `AssertionError: plan["ready"] is True` | يبحث عن الأرشيفات الخام غير المتتبعة في `data/raw/` (`tatoeba_cc0`, `qnl`, `wto`) |
| 2 | `tests/test_phase10_7_split_regeneration.py::test_phase10_3_regenerated_splits_and_run_manifest` | `AssertionError` | غياب الملف غير المتتبع `data/processed/phase10_3/run_manifest.json` |
| 3 | `tests/test_phase10_7_split_regeneration.py::test_phase10_3_sqlite_provenance_completeness` | `AssertionError: assert 0 == 14` | ينشئ قاعدة فارغة لأن `data/metadata/phase10_3_corpus.sqlite3` مستثناة في `.gitignore` |
| 4 | `tests/test_phase10_8_artifact_integrity.py::test_sqlite_files_table_and_full_phase10_8_integrity_audit` | `AssertionError: assert False is True` | غياب جدول البيانات المعبأ في `data/metadata/phase10_3_corpus.sqlite3` |
| 5 | `tests/test_phase10_9_leakage_similarity.py::test_phase10_3_splits_have_zero_document_and_translation_group_leakage` | `FileNotFoundError` | غياب `data/processed/phase10_3/splits/train.jsonl` |
| 6 | `tests/test_phase10_10_multilingual_quality.py::test_phase10_3_multilingual_quality_passes` | `FileNotFoundError` | غياب `data/processed/phase10_3/splits/train.jsonl` |
| 7 | `tests/test_phase10_11_training_readiness.py::test_phase10_11_training_readiness_passes_on_cpu` | `ValueError: dataset needs at least 129 tokens` | يبني شريحة فارغة (`0` توكن) لغياب ملفات `data/processed/phase10_3/splits/*.jsonl` |
| 8 | `tests/test_phase10_12_final_certification.py::test_phase10_12_final_certification_all_gates_pass` | `FileNotFoundError` | غياب `data/processed/phase10_3/run_manifest.json` |
| 9 | `tests/test_phase10_closure_v3.py::test_phase10_v3_sqlite_migration_integrity_and_provenance` | `sqlite3.OperationalError: unable to open database file` | محاولة فتح `data/metadata/corpus.sqlite3?mode=ro` غير الموجود في Git |
| 10 | `tests/test_phase10_closure_v3.py::test_phase10_v3_review_decisions_are_resolved_and_dry_run_only` | `AssertionError` | غياب المجلد `reports/phase10/final_closure_v3/reviewed_splits` المستثنى في `.gitignore:85` |
| 11 | `tests/test_phase13_initial_training.py::test_phase13_multilingual_splits_preparation` | `FileNotFoundError` | الدالة `prepare_phase13_multilingual_splits` تفترض افتراضياً وجود `data/processed/phase10_3/splits/train.jsonl` بدلاً من `v1_2_corpus` المتتبعة! |

- **الاختبار المتجاوز الوحيد (`Skipped`):** `tests/test_phase10_4_qnl_adapter.py::test_real_qnl_archive_validation_and_adapter_smoke` — يتجاوز التشغيل بـ `pytest.skip` عند عدم وجود ملف أرشيف `QNL` الخام على القرص.

---

## 4. تقييم فئات الاختبارات الثماني (`Quality Assurance Coverage`)

| فئة الاختبار | الحالة الفعلية | الملاحظات الجنائية |
|---|---|---|
| **Unit Tests** | **قوية (`250` ناجحة)** | تغطية ممتازة لـ `ByteTokenizer`، `GPT`، `Trainer`، `TokenSequenceDataset`، التنظيف ومنع التكرار |
| **Integration Tests** | **ضعيفة / مخادعة جزئياً (`FND-031`)** | اختبارات `test_phase13..24` تتحقق من `if not report_path.is_file():` وبما أن ملفات JSON للتقارير مخزنة مسبقاً في `reports/phase*`، فإن هذه الاختبارات **تقرأ ملف JSON ثابتاً وتنجح دون تشغيل الكود الفعلي!** (وعند تشغيل `run_stage_i_security_verification` فعلياً اليوم يفشل بسبب تغير الوضع الافتراضي للنموذج!) |
| **E2E Browser Tests** | **غائبة (`NOT_IMPLEMENTED`)** | فحص `ui/chat_app.py` يبحث فقط عن نصوص داخل ملف HTML خام (`"renameSession(" in html`) دون تشغيل متصفح حقيقي، ولذلك لم يكتشف خطأ `cleanAnswerFormat is not defined` |
| **Contract Tests** | **غائبة (`NOT_IMPLEMENTED`)** | لا توجد اختبارات عقود لمحولات مزودي الذكاء الاصطناعي أو مخطط `OpenAPI` |
| **Security Tests** | **سطحية ومضللة (`BROKEN`)** | `api/security_performance.py` يختبر سلسلتين نصيتين فقط ويستغل هو نفسه ثغرة تسجيل `role="admin"` دون اعتبارها ثغرة! |
| **Load Tests** | **مصغرة جداً (`PARTIALLY_IMPLEMENTED`)** | `16` طلباً داخل الذاكرة فقط؛ لا توجد اختبارات حمل HTTP حقيقية (`k6`/`Locust`) |
| **Database Tests** | **جزئية** | تختبر `SQLite WAL` والنسخ الاحتياطي، لكن لا توجد اختبارات قيود علائقية أو سباقات تزامن للحصص (`PostgreSQL`) |
| **Regression Tests** | **موجودة للنموذج وخط البيانات** | لكن `11` منها مكسورة في المستودع النظيف كما وُثّق أعلاه |
