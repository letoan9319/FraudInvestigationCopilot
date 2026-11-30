export const explanations = {
  A01: [
    {
      title: "Nhánh dòng tiền theo thời gian",
      text: "Tiền đi từ V001 qua M101, M102 rồi đến M103. Ba giao dịch nối tiếp đúng chiều và thứ tự thời gian.",
      evidenceIds: ["T101", "T102", "T103"],
    },
    {
      title: "Vì sao T104 bị loại khỏi nhánh này?",
      text: "T104 chuyển tiền từ M101 đến M104 trước khi M101 nhận tiền từ V001 qua T101. Vì vậy, T104 không thể là chặng tiếp theo của dòng tiền xuất phát từ V001.",
      evidenceIds: ["T104", "T101"],
    },
    {
      title: "Dùng chung thiết bị · +25 điểm",
      text: "E101 và E102 ghi nhận hai tài khoản nhận tiền M102 và M103 cùng sử dụng thiết bị D007. Đây là dấu hiệu cần xác minh.",
      evidenceIds: ["E101", "E102"],
    },
  ],
  C04: [
    {
      title: "Vì sao C04 được 0 điểm?",
      text: "Ba tài khoản cùng truy cập từ IP của Wi-Fi quán cà phê, nhưng mỗi tài khoản dùng một thiết bị riêng. Trùng IP chỉ là ngữ cảnh mạng và không cộng điểm. Giao dịch TC401 không làm khớp quy tắc cảnh báo nào trong hồ sơ.",
      evidenceIds: ["IC401", "IC402", "IC403", "EC401", "EC402", "EC403", "TC401"],
    },
  ],
};
