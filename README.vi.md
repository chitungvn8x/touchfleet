<p align="center"><img src="assets/icon.png" width="112" alt="Biểu tượng TouchFleet"></p>
<h1 align="center">TouchFleet</h1>
<p align="center">Xem và điều khiển tất cả phone Android cạnh nhau trong một cửa sổ Windows.<br>
<a href="README.md">English</a></p>

![TouchFleet hiển thị bốn phone, một phone được phóng to](docs/screenshot.png)

*Màn hình phone trong ảnh chỉ là hình minh họa.*

## Tính năng

- **Xem trực tiếp** mọi phone nối qua USB, Wi-Fi hoặc giả lập, dùng [scrcpy](https://github.com/Genymobile/scrcpy).
- **Đồng bộ thao tác**: chọn một *Master* và nhiều *Slave*. Chạm, vuốt, gõ phím trên Master sẽ lặp lại trên các Slave, theo đúng tỷ lệ từng màn hình. Dùng được chuột PC lẫn ngón tay chạm thẳng lên phone Master.
- **Tự sắp xếp**: các phone luôn nằm cạnh nhau, cửa sổ ôm sát phone. Kéo viền thì tất cả co giãn theo. Nút mở rộng phóng to một phone 30% mà không che phone khác.
- **Đổi chỗ phone**: kéo tên phone thả vào phone khác. Vị trí được nhớ cho lần mở sau.
- **Zoom nội dung**: nút kính lúp + và − chụm hoặc tách hai ngón trên màn hình phone.
- **Chỉ xem**: nút con mắt chặn mọi thao tác từ PC lên phone cho đến khi bạn mở khóa.
- **Ẩn/hiện** từng phone, hoặc lọc theo USB, Wi-Fi, giả lập.
- **Menu chuột phải** trên mỗi phone: chuyển/đóng ứng dụng, ứng dụng gần nhất, cài APK, nhập/xuất tệp, đổi tên, mở cài đặt, khởi động lại, tạm tắt hiển thị cho nhẹ máy.

## Yêu cầu

- Windows 10 hoặc 11, 64-bit
- Phone Android đã bật **Gỡ lỗi USB**

Không cần root, không cần cài app lên phone.

## Bắt đầu

### 1. Chuẩn bị từng phone

1. Vào **Cài đặt → Thông tin điện thoại**, chạm **Số hiệu bản tạo** bảy lần.
2. Trong **Tùy chọn nhà phát triển**, bật **Gỡ lỗi USB**.
3. Cắm cáp và đồng ý với câu hỏi "Cho phép gỡ lỗi USB?".

Phone Xiaomi, Redmi, POCO cần bật thêm **Gỡ lỗi USB (Cài đặt bảo mật)**, nếu không phone sẽ không nhận chạm.

### 2. Chạy TouchFleet

**Bản đóng gói:** tải file ZIP ở mục [Releases](../../releases), giải nén rồi chạy `TouchFleet.exe`. File chưa có chữ ký số nên lần đầu Windows SmartScreen có thể cảnh báo.

**Từ mã nguồn:** cài [Python 3.10+](https://www.python.org/downloads/) (nhớ tick *Add Python to PATH*), rồi:

```bat
git clone https://github.com/chitungvn8x/touchfleet.git
cd touchfleet
start.bat
```

Lần chạy đầu sẽ tự tạo môi trường và cài thư viện. Đã có sẵn scrcpy và adb.

### 3. Đồng bộ nhiều phone

1. Bấm **Master** trên phone bạn muốn điều khiển.
2. Bấm **Slave** trên từng phone cần làm theo.
3. Bấm **SYNC** trên thanh công cụ.

Bấm trực tiếp lên một Slave thì chỉ phone đó nhận, kể cả khi đang bật đồng bộ.

### Phone qua Wi-Fi

Cắm cáp một lần, chạy hai lệnh sau rồi rút cáp:

```bat
third_party\scrcpy\adb.exe tcpip 5555
third_party\scrcpy\adb.exe connect IP_CUA_PHONE:5555
```

Với bản đóng gói, `adb.exe` nằm trong `_internal\third_party\scrcpy`. Sau đó TouchFleet nhớ phone và tự nối lại, kể cả khi PC khởi động lại (menu **Phone** > **Tự nối lại phone Wi-Fi**). Nếu chính phone khởi động lại, đa số máy phải cắm cáp làm lại; nếu phone đổi IP thì chạy lại lệnh `connect`.

## Cần biết

- **Đồng bộ lặp lại vị trí chạm.** Nếu Slave đang ở màn hình khác, cú chạm sẽ rơi vào thứ đang hiện ở đó.
- Thao tác được gửi khi bạn nhả chuột, nên kéo thả không theo thời gian thực.
- Bàn phím chỉ gửi được ký tự không dấu.
- Phone đang ẩn hoặc tạm tắt hiển thị vẫn làm theo Master nếu là Slave.
- Chưa cài được gói `.apks`, `.xapk`.
- Tệp nhập vào nằm ở thư mục `Download` của phone, không ghi đè tệp cũ.

## Riêng tư và an toàn

- TouchFleet chỉ kết nối tới phone của bạn qua adb. Không tài khoản, không thu thập dữ liệu, không tự kiểm tra cập nhật.
- App dùng hook chuột và bàn phím toàn hệ thống, vì video là cửa sổ riêng của scrcpy. Chuột chỉ được tính khi bấm lên phone trong cửa sổ TouchFleet, phím chỉ được tính khi TouchFleet đang là cửa sổ hoạt động. Mã nguồn ở [`input_capture.py`](src/core/input_capture.py).
- Vì có hook, một số phần mềm diệt virus có thể cảnh báo. Bạn có thể tự build từ mã nguồn.
- Tên phone lưu tại `%APPDATA%\TouchFleet`. Có nhật ký thao tác dành cho người viết công cụ, mặc định **tắt**, xem [`input_event_log.py`](src/core/input_event_log.py).
- Gỡ lỗi USB cho máy tính toàn quyền với phone. Chỉ đồng ý trên máy bạn tin tưởng.

Chỉ dùng với thiết bị của bạn hoặc được phép điều khiển. Một số ứng dụng và game cấm thao tác tự động hoặc đồng bộ, hãy xem quy định của họ.

## Xử lý sự cố

| Vấn đề | Cách thử |
| --- | --- |
| Không thấy phone | Chạy `adb devices`. Nếu báo `unauthorized`, đồng ý trên phone. Nếu không có, đổi cáp hoặc cài driver USB của hãng. |
| Có hình nhưng không nhận chạm | Phone Xiaomi: bật *Gỡ lỗi USB (Cài đặt bảo mật)*. |
| Phone đứng ở `STARTING...` | Mở khóa phone. Nếu vẫn không lên, gửi `%TEMP%\TouchFleet\logs\scrcpy_<serial>.log` kèm issue. |
| Chạm tay trên Master không đồng bộ | Một số phone không cho adb đọc cảm ứng. Hãy dùng chuột PC. |

Log có chứa số serial của phone. Hãy xóa trước khi đăng công khai.

## Giấy phép

[MIT](LICENSE). Phần mềm đi kèm giữ giấy phép riêng, xem [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
