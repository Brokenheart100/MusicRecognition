namespace MusicRecognition.Application;

// 识别/排版的阶段进度文件：ToolEngine 在任务目录里原子写入，ScoreService 轮询时只读。
// 进度百分比来自 runtime 实际完成的阶段里程碑（例如 Audiveris 步骤、VLM 扫描/确认、Copisteria 阶段），
// 不是按耗时估算；运行中最多 99，真正就绪后才由前端显示 100。
public static class JobProgressFiles
{
    // 识别进度按页任务目录保存；每次尝试开始时由 ToolEngine 清空重写。
    public const string Recognition = "recognition-progress.json";

    // 排版进度和修订号绑定，避免旧版本渲染残留的进度被新修订误读。
    public static string Layout(int version) => FormattableString.Invariant($"layout-progress-{version}.json");
}
