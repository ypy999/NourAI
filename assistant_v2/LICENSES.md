# سجل التراخيص ومصادر الأوزان المُتحقق منها (`LICENSES.md`)

- **تاريخ آخر تحقق:** `2026-12-02`
- **مسار المشروع المعزول:** `D:\NourAI\assistant_v2\`

تم التحقق المباشر من الصفحات الرسمية للنماذج وملفات `LICENSE` و`README.md` عبر `Hugging Face Hub` و`GitHub` قبل الاستخدام. جميع المكونات المعتمدة تحمل تراخيص مفتوحة المصدر واضحة وصريحة.

---

## 1. إعادة التحقق الرسمي للنموذج المختار (`Jais-3-0.9B` وصيغة `GGUF`)

تمت إعادة التحقق من سلسلة المصدر والملكية والترخيص للنموذج المرشح `Jais-3-0.9B` كما يلي:

1. **صفحة النموذج الأساسي الرسمية (`Base Model Official Page`):**
   - الرابط: https://huggingface.co/inception42/Jais-3-0.9B
   - الملف المرجعي الذي تم فحصه: https://huggingface.co/inception42/Jais-3-0.9B/raw/main/README.md
   - الترخيص المعلن في ترويسة البطاقة الرسمية: `license: apache-2.0`
   - الإحالة الرسمية الصريحة لمستودع `GGUF` داخل صفحة النموذج الأساسي (قسم `Other formats`):
     > `GGUF for llama.cpp and Ollama: [IFM/Jais-3-0.9B-GGUF](https://huggingface.co/IFM/Jais-3-0.9B-GGUF)`
     ضمن المجموعة الرسمية لمعهد نماذج الأساس (`Institute of Foundation Models — IFM`): https://huggingface.co/collections/IFM/jais-3-6abba9df4f1173ec7ce2929d والتقرير التقني الرسمي: https://ifm.ai/blog/jais3/

2. **مستودع أوزان `GGUF` الرسمي (`Official GGUF Repository`):**
   - الرابط: https://huggingface.co/IFM/Jais-3-0.9B-GGUF
   - نص الترخيص الكامل المُتحقق منه حرفياً (`Apache License, Version 2.0, January 2004`):
     https://huggingface.co/IFM/Jais-3-0.9B-GGUF/blob/main/LICENSE
     (الرابط الخام: https://huggingface.co/IFM/Jais-3-0.9B-GGUF/raw/main/LICENSE)
   - رابط ملف النموذج المكمّم المستخدم محلياً (`Q4_K_M`, `635.33 MB`):
     https://huggingface.co/IFM/Jais-3-0.9B-GGUF/resolve/main/Jais-3-0.9B-Q4_K_M.gguf

---

## 2. جدول جميع المكونات والنماذج المُستخدمة في المشروع

| المكون | الجهة الناشرة | الرابط الرسمي | ملف الترخيص المُتحقق منه | نوع الترخيص | الاستخدام في المشروع |
|---|---|---|---|---|---|
| **llama.cpp (`b12926`)** | `ggml-org` | https://github.com/ggml-org/llama.cpp | https://github.com/ggml-org/llama.cpp/blob/master/LICENSE | **MIT License** | محرك الاستدلال المحلي على المعالج (`llama-server.exe`) |
| **Jais-3-0.9B (Q4_K_M)** | `IFM` / `Inception42` | https://huggingface.co/IFM/Jais-3-0.9B-GGUF | https://huggingface.co/IFM/Jais-3-0.9B-GGUF/blob/main/LICENSE | **Apache-2.0** | **النموذج الرئيسي المعتمد** للمساعد العربي المحلي |
| **Qwen2.5-1.5B-Instruct (Q4_K_M)** | `Qwen (Alibaba Cloud)` | https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF | https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/blob/main/LICENSE | **Apache-2.0** | نموذج مقارنة في المرحلة الأولى فقط |
| **RightNow-Arabic-0.5B-Turbo (Q4_K_M)** | `RightNow AI` | https://huggingface.co/RightNowAI/RightNow-Arabic-0.5B-Turbo | https://huggingface.co/RightNowAI/RightNow-Arabic-0.5B-Turbo/blob/main/README.md (`license: apache-2.0`) | **Apache-2.0** | نموذج مقارنة في المرحلة الأولى فقط |

---

## 3. مجموعات أسئلة التقييم المحلية

- `benchmarks/arabic_30_questions.json`: `30` سؤالاً عربياً أصلياً كُتبت محلياً للمقارنة والضبط في المرحلتين `1` و`2`.
- `benchmarks/arabic_15_holdout_hallucination.json`: `15` سؤالاً عربياً أصلياً معزولاً (`Holdout`) لفحص الهلوسة فقط (غير مستعملة في أي ضبط).
- لم يتم تنزيل أو استيراد أي مجموعة بيانات تدريب خارجية حتى الآن.
