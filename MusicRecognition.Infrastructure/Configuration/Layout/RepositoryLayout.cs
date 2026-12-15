namespace MusicRecognition.Infrastructure.Configuration.Layout;

// 开发版和构建入口使用的仓库布局。
// .tools 只用于仓库内工具；安装版不依赖这个目录。
public sealed record RepositoryLayout(
    string Root,
    string ScriptsRoot,
    string RuntimeScriptsRoot,
    string ToolsRoot)
{
    public string SetupScriptPath => Path.Combine(ScriptsRoot, "setup", "bootstrap-local-runtime.ps1");

    // 保留旧 LocalHostOptions 的语义：配置值相对 repositoryRoot 解析，
    // 留空时仍返回与传入根直接拼接的路径。
    public static string ResolveSetupScript(string repositoryRoot, string? setupScript)
    {
        if (string.IsNullOrWhiteSpace(setupScript))
            return Path.Combine(repositoryRoot, "scripts", "setup", "bootstrap-local-runtime.ps1");
        return LayoutPaths.ResolvePath(setupScript, repositoryRoot);
    }
}
