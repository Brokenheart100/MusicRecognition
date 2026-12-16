namespace MusicRecognition.Application.Enums;

// 乐谱字形模板族（music font）：识别引擎按字体族选择符头模板。
// Auto 让运行时按 PDF 内嵌字体或页面字形自动判断，低置信时回退 Bravura；Bravura/Leland/Primus 为用户显式指定。
public enum MusicFontFamily { Auto, Bravura, Leland, Primus }
