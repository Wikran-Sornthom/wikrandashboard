# พากย์เสียงไทยอัตโนมัติ (Thai Dubbing)

แปลงซับไตเติลภาษาไทย (.srt) หรือบทบรรยาย (.txt) เป็นเสียงพากย์ไทย แล้วใส่กลับเข้าวิดีโอ
ใช้เสียง Neural ของ Microsoft Edge TTS (ฟรี ไม่ต้องใช้ API key)

## ติดตั้ง
```bash
pip install -r requirements.txt     # edge-tts
# และต้องมี ffmpeg (เช่น  brew install ffmpeg  /  sudo apt install ffmpeg)
```

## ใช้งาน
```bash
# พากย์ตามซับ แล้วรวมกับวิดีโอ (เสียงเดิมเบาลงเป็นพื้นหลัง 15%)
python thai_dub.py sample_th.srt --video input.mp4 -o output_th.mp4

# ตัดเสียงเดิมออก ใช้เสียงผู้ชาย
python thai_dub.py sample_th.srt --video input.mp4 --mute-original --voice niwat -o out.mp4

# อ่านบทบรรยายจากไฟล์ข้อความ ได้ไฟล์ mp3
python thai_dub.py script.txt -o narration.mp3
```

| ตัวเลือก | ความหมาย |
|---|---|
| `--voice` | `premwadee` (หญิง, ค่าเริ่ม), `niwat` (ชาย), `achara` หรือชื่อเสียง Edge TTS เต็ม |
| `--rate` / `--pitch` | ความเร็ว/ระดับเสียง เช่น `--rate +10%` `--pitch -5Hz` |
| `--max-speed` | เร่งเสียงได้สูงสุดกี่เท่าเพื่อให้พอดีกับเวลาซับ (ค่าเริ่ม 1.6) |
| `--bg-volume` | ความดังเสียงต้นฉบับ 0–1 (ค่าเริ่ม 0.15) |
| `--mute-original` | ตัดเสียงต้นฉบับทิ้ง |

**หลายผู้พูด:** ใส่ `[M]` (ชาย) หรือ `[F]` (หญิง) หน้าข้อความในซับแต่ละบรรทัด

## หลักการทำงาน
1. อ่านซับ → ล้างแท็ก `<i>` `{\an8}` ออก
2. สังเคราะห์เสียงทีละประโยคพร้อมกันหลายประโยค (`--concurrency`)
3. ถ้าเสียงยาวกว่าช่วงซับ จะเร่งด้วย `atempo` (ระดับเสียงไม่เพี้ยน) ให้พอดี
4. วางเสียงตามเวลาซับบนไทม์ไลน์ แล้ว mix กับวิดีโอด้วย ffmpeg
