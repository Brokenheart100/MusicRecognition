namespace MusicRecognition.Infrastructure.Configuration.Layout;

// 一次按用户安装的只读布局。
// 安装根由安装器决定；app/<version> 放程序，local 放用户数据，bin 放启动器。
public sealed record InstallationLayout(
    string InstallRoot,
    string AppRoot,
    string VersionRoot,
    string CurrentPointer,
    string StatePath,
    string DataRoot,
    string LauncherPath)
{
    public string BinRoot => Path.Combine(InstallRoot, "bin");
}
