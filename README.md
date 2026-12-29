# Luyện trắc nghiệm từ sách

Thả file sách (PDF, Word, TXT) đã có sẵn câu hỏi trắc nghiệm, đáp án và lời giải vào ứng dụng.
Ứng dụng tự tạo ngân hàng câu hỏi để bạn luyện tập, theo dõi tiến độ và chỉ ra phần nào
**cần cải thiện**, phần nào **cần ôn tập**.

## Tính năng

| Mục | Làm gì |
|---|---|
| 📥 **Nhập sách** | Đọc PDF / EPUB / DOCX / TXT / MD / JSON. Tách chương, câu hỏi, phương án, đáp án, lời giải. Xem trước trước khi lưu. |
| ✍️ **Luyện tập** | 8 chế độ: Thông minh, Ôn câu đến hạn, Tập trung điểm yếu, Câu mới, Làm lại câu sai, Câu đã đánh dấu, Ngẫu nhiên, Thi thử. Hiện đáp án và lời giải ngay sau mỗi câu (trừ Thi thử). Hỗ trợ câu nhiều đáp án. |
| 📊 **Tổng quan** | Số câu đã làm/thành thạo, độ chính xác, chuỗi ngày học, gợi ý việc nên làm hôm nay, tình trạng từng chương. |
| 🔎 **Phân tích** | Độ chính xác gần đây theo chương/chủ đề, xếp loại 🔴 Cần cải thiện / 🟠 Cần ôn tập / 🟢 Vững, xu hướng theo ngày, những câu hay sai nhất. |
| 📚 **Ngân hàng câu hỏi** | Tìm kiếm, sửa câu hỏi/đáp án/lời giải, đánh dấu, xóa; quản lý sách; xuất JSON. |

Giao diện app bằng **tiếng Anh**. Sách tiếng Việt và tiếng Anh đều đọc được.

### Các kiểu học

| Trang | Dùng để |
|---|---|
| ✍️ **Practice** | Luyện có đáp án ngay sau mỗi câu; 8 chế độ (Smart, ôn câu đến hạn, điểm yếu, câu sai...); lọc theo chương và **chủ đề** |
| 📝 **Mock exam** | Thi thử như thi thật: số câu chia theo tỉ lệ domain in trong sách (vd CRISC 26/20/32/22%), đồng hồ đếm ngược, hết giờ tự nộp, chuyển câu tự do, đánh dấu xem lại, chấm điểm theo domain, lịch sử điểm |
| 🃏 **Flashcards** | Nghĩ đáp án trong đầu → lật thẻ → tự chấm *Knew it / Didn't know*; kết quả vào lịch ôn |

**🗂 Chủ đề nhỏ hơn domain:** *Question bank → Topics*: Claude đọc các câu trong mỗi chương, đề xuất 6–15 chủ đề cụ thể và
xếp từng câu vào một chủ đề (khoảng $1–2 cho 600 câu). Sau đó luyện, lật thẻ và xem thống kê theo chủ đề; Dashboard hiện
các chủ đề nên tập trung.

**🌙 Giao diện tối:** công tắc *Dark mode* ở thanh bên, được lưu lại cho lần sau.

### 🔑 API key cho phần giải thích chi tiết

Chỉ cần **một** khoá của bất kỳ nhà cung cấp nào, dán trong **⚙️ Settings → Add a provider** (có nút *Test key*,
tải danh sách model thật) hoặc đặt trong Streamlit Secrets (được ưu tiên):

| Nhà cung cấp | Nhãn | Tên trong Secrets |
|---|---|---|
| Google Gemini | ⭐ Nên dùng · miễn phí | `GEMINI_API_KEY` |
| Groq / Mistral / OpenRouter | miễn phí (có giới hạn) | `GROQ_API_KEY` / `MISTRAL_API_KEY` / `OPENROUTER_API_KEY` |
| Anthropic Claude | trả phí · tốt nhất | `ANTHROPIC_API_KEY` |
| DeepSeek / OpenAI / xAI | trả phí | `DEEPSEEK_API_KEY` / `OPENAI_API_KEY` / `XAI_API_KEY` |
| Khác (chuẩn API kiểu OpenAI) | nâng cao | `CUSTOM_LLM_API_KEY` + `CUSTOM_LLM_BASE_URL` |

Mọi nhà cung cấp đều dùng được cho 🧠 *Explain it simply*; 🗂 *Topics* và đọc sách bằng AI cần khoá Claude.
File sao lưu không bao giờ chứa khoá.

### 🧠 Phân tích dễ nhớ (Study notes)

Sau khi trả lời, bấm **🧠 Explain it simply**. Claude viết ghi chú ngắn **dựa trên đúng đáp án và lời giải của sách**
(không bao giờ đổi đáp án), gồm: khái niệm cốt lõi, vì sao đáp án đúng, vì sao các phương án khác sai, bẫy đề thi
(MOST/FIRST/BEST...), câu ghi nhớ, cách áp dụng khi làm việc, quy tắc chung cho câu tương tự. Chọn ngôn ngữ ghi chú
(English/Tiếng Việt) ở thanh bên. Ghi chú được lưu, mỗi câu chỉ tốn phí một lần. Tab **Question bank → 🧠 Study notes**
tạo ghi chú cho cả chương/cả sách (ước tính ~$0,02/câu với Claude Opus).

Cần khóa API: thêm `ANTHROPIC_API_KEY = "sk-ant-..."` vào **Secrets** của app trên Streamlit.

### Hai cách đọc sách

1. **Tự động theo định dạng** (miễn phí, offline): nhận ra các kiểu trình bày phổ biến:
   `Câu 1.` / `1.` / `Question 1:`; phương án `A.` `B)` `c.` (mỗi dòng một phương án hoặc chung một dòng);
   đáp án `Đáp án: B`, `ĐA: B`, `Answer: B`, phương án đánh dấu `*`; lời giải `Giải thích:` / `Lời giải:`;
   bảng đáp án ở cuối chương hoặc cuối sách (`1.A 2.C ...`, `Câu 1: B. Vì ...`, bảng 2 hàng số/chữ);
   sách 2 cột.
   **PDF scan** (mỗi trang là ảnh) được nhận dạng chữ bằng **OCR Tesseract** (miễn phí, chạy song song nhiều trang,
   khoảng 3 phút cho sách 300 trang). Parser chịu được lỗi OCR hay gặp (số câu đọc nhầm, ký tự rác, `Ais the correct answer`),
   bỏ tiêu đề/chân trang lặp lại, và nhận định dạng sách luyện thi chứng chỉ (`DOMAIN 1—...`, `D is the correct answer.`,
   `Justification:`). Câu in lại (vd đề thi mẫu cuối sách) được tự loại bỏ. Có thể chọn chỉ đọc một khoảng trang.
2. **AI Claude**: cho PDF scan, sách có hình, bố cục phức tạp. Claude đọc trực tiếp từng đoạn 8 trang PDF và
   trả về dữ liệu có cấu trúc, kèm *chủ đề* cho từng câu (để phân tích chi tiết hơn chương).
   Ứng dụng hiện chi phí ước tính trước khi chạy (Claude Opus: khoảng $3 cho mỗi 100 trang, tùy độ dày chữ).

### Độ chính xác của đáp án

Ứng dụng chỉ cho luyện những câu có đáp án **chắc chắn**:

- **File có chữ thật** (PDF thường, Word, TXT): đáp án lấy đúng như sách in.
- **PDF scan (OCR)**: chữ cái đáp án của mỗi câu được đọc **hai lần độc lập**. Lần đầu khi OCR cả trang, lần hai OCR
  riêng ô chữ cái đã phóng to. Chỉ khi hai lần khớp nhau và độ tin cậy OCR ≥ 75% thì đáp án mới được coi là đã xác minh.
- Các trường hợp còn lại bị đánh dấu **🔍 Cần kiểm tra** và **chưa được đưa vào luyện tập**: OCR không chắc, đáp án trong câu
  khác bảng đáp án, đáp án chỉ ghép được theo thứ tự, đáp án lấy từ dấu * trên trang scan, hoặc bạn bấm **⚠️ Báo đáp án sai**
  khi luyện. Trong *Ngân hàng câu hỏi*, mỗi câu này hiện **ảnh cắt dòng đáp án trong sách**. Bạn bấm **✅ Đáp án đúng**
  hoặc sửa lại đáp án.

Thử với sách *CRISC Review Questions, Answers & Explanations 6th Edition* (PDF scan 302 trang): đọc được 600/600 câu,
593 câu được xác minh tự động, 7 câu cần xác nhận (ảnh gốc cho thấy cả 7 đều đúng). Tra chéo 150 câu với bảng đáp án
đề thi mẫu của chính cuốn sách: 148 khớp. 2 câu lệch là do bảng đáp án đề mẫu ghi khác trang câu hỏi; app đọc đúng như
trang câu hỏi in.

Ứng dụng không phát hiện được lỗi do **chính sách in sai**. Gặp câu nghi ngờ, hãy bấm *Báo đáp án sai*.

### Cách tính "cần cải thiện" và "cần ôn tập"

- Mỗi câu theo **lịch lặp lại ngắt quãng** (hệ hộp Leitner). Trả lời đúng thì câu được hẹn ôn lại sau
  1 → 3 → 7 → 16 → 35 ngày. Trả lời sai thì câu quay về đầu và phải ôn lại ngay.
  Câu ở hộp 4–5 được tính là **thành thạo**.
- **Cần cải thiện** 🔴: tỉ lệ đúng trong 20 lượt gần nhất của chương dưới 60% (khi đã làm ít nhất 5 lượt),
  nghĩa là bạn chưa nắm phần này.
- **Cần ôn tập** 🟠: nhiều câu đến hạn ôn, hoặc 14 ngày trở lên chưa luyện,
  nghĩa là bạn từng biết nhưng có nguy cơ quên.
- Các chương được xếp theo **điểm ưu tiên** (tỉ lệ sai gần đây, số câu đến hạn, phần chưa làm, mức thành thạo),
  và chế độ *Thông minh* / *Tập trung điểm yếu* dựa vào đó để chọn câu.

Các ngưỡng nằm ở đầu file `mcqapp/analytics.py` và `mcqapp/srs.py` nếu bạn muốn chỉnh.

## Cài đặt và chạy

Cần Python 3.10 trở lên.

```bash
pip install -r requirements.txt
```

Để đọc PDF scan cần cài thêm Tesseract OCR (Streamlit Community Cloud tự cài nhờ file `packages.txt`):

```bash
sudo apt-get install tesseract-ocr tesseract-ocr-vie
```

Trên Windows: cài từ https://github.com/UB-Mannheim/tesseract/wiki và nhớ chọn thêm gói tiếng Việt.

```bash
streamlit run app.py
```

Trình duyệt sẽ mở `http://localhost:8501`. Dữ liệu lưu trong `data/mcq.db` (SQLite), hãy sao lưu file này.
Muốn dùng file khác thì đặt biến môi trường `MCQ_DB=/đường/dẫn/khác.db`.

Thử ngay với sách mẫu: vào **Nhập sách**, chọn `samples/sach_mau.txt`.

### Giữ dữ liệu qua các lần deploy (Neon Postgres, miễn phí)

Streamlit Community Cloud xóa file của app mỗi lần khởi động lại, nên database SQLite mặc định sẽ mất sau mỗi lần
deploy. Để lưu vĩnh viễn, dùng một database Postgres miễn phí trên Neon:

1. Đăng ký tại https://neon.tech (đăng nhập bằng GitHub được) → **Create project** (chọn vùng gần bạn, ví dụ Singapore).
2. Ở **Connection Details**, chép chuỗi kết nối dạng `postgresql://user:password@...neon.tech/neondb?sslmode=require`.
3. Trên Streamlit: app → ⋮ → **Settings → Secrets**, thêm dòng `DATABASE_URL = "chuỗi vừa chép"` rồi **Save**.

Thanh bên hiện **💾 Progress is saved permanently (Postgres)** là đã xong. Không đặt `DATABASE_URL` thì app dùng
SQLite như cũ và hiện cảnh báo *Temporary storage*.

**Sao lưu dự phòng:** *Question bank → Manage books → Backup & restore* tải toàn bộ dữ liệu (sách, câu hỏi, lịch sử
làm bài, lịch ôn, đánh dấu, ghi chú) về một file, và khôi phục lại từ file đó (dùng được giữa SQLite và Postgres).

### Đặt mật khẩu đăng nhập

Ứng dụng chỉ cho vào khi nhập đúng mật khẩu `APP_PASSWORD` (nhập sai 5 lần thì bị khóa 60 giây).
Nếu không đặt mật khẩu, ai mở được trang cũng vào được: chỉ nên để trống khi chạy trên máy riêng.

- **Streamlit Community Cloud**: App settings → **Secrets**, thêm dòng `APP_PASSWORD = "mật khẩu của bạn"`.
- **Trên máy**: tạo file `.streamlit/secrets.toml` (file này không bị đưa lên GitHub) với cùng dòng trên,
  hoặc đặt biến môi trường `APP_PASSWORD`.

### Bật chế độ AI (tùy chọn)

Đăng nhập tài khoản Claude Console (khác tài khoản claude.ai) bằng trình duyệt:

```bash
ant auth login
```

Hoặc đặt biến môi trường `ANTHROPIC_API_KEY` bằng khóa API lấy từ Claude Console. Sau đó khởi động lại ứng dụng.

## Cấu trúc mã

```
app.py                      điều hướng các trang (Streamlit)
mcqapp/
  importers/
    readers.py              đọc chữ từ PDF (xử lý 2 cột) / EPUB / DOCX / TXT
    rule_parser.py          tách câu hỏi theo quy tắc
    ai_parser.py            tách câu hỏi bằng Claude (structured output)
    merge.py                ghép bảng đáp án/lời giải tách rời vào câu hỏi, lọc câu trùng
  db.py                     SQLite: sách, câu hỏi, lượt làm, lịch ôn; chọn câu cho từng chế độ
  srs.py                    lặp lại ngắt quãng (Leitner)
  analytics.py              thống kê, xếp loại chương, gợi ý
  ui/                       các trang giao diện
tests/                      kiểm thử (pytest)
```

Chạy kiểm thử:

```bash
pytest
```

## Tham khảo

- [serhanylmz/mcq](https://github.com/serhanylmz/mcq): ý tưởng đọc PDF bằng mô hình thị giác theo từng trang, xử lý câu không hợp lệ.
- [khushikumarigupta14/pdf-mcq-extractor](https://github.com/khushikumarigupta14/pdf-mcq-extractor): ý tưởng tách câu hỏi bằng regex và ghép với "Answer Sheet" ở cuối file.
