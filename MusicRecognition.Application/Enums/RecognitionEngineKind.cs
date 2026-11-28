namespace MusicRecognition.Application.Enums;

// 识别引擎（recognition engine）：当前只有 Audiveris。
// 保留枚举作为扩展点；新增引擎时在这里增加成员，并在基础设施层实现对应适配。
public enum RecognitionEngineKind { Audiveris }
