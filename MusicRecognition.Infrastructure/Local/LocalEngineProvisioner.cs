using System.Diagnostics;
using System.Text;
using System.Text.Json;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Exceptions;
using MusicRecognition.Infrastructure.Configuration;
using MusicRecognition.Infrastructure.Diagnostics;
using Microsoft.Extensions.Logging;

namespace MusicRecognition.Infrastructure.Local;

// 在本机后台运行 bootstrap-local-runtime.ps1。
// 一次只允许一个安装/修复动作；输出只返回错误码和可读提示，绝不把安装路径带到界面。
public sealed class LocalEngineProvisioner(LocalHostOptions host, RecognitionOptions recognition, LocalEngineService engine, ILogger<LocalEngineProvisioner> logger)
{
    private readonly object gate = new();
    private Operation? operation;
    private Process? process;
    private CancellationTokenSource? cancellation;

    public bool IsRunning
    {
        get { lock (gate) return operation is { State: "running" or "cancelling" }; }
    }

    public LocalEngineOperationView Start(string? mode, string? existingRoot, string? proxy)
    {
        if (!OperatingSystem.IsWindows())
            throw new RequestFailure(400, "local-engine-unsupported", "本机引擎安装只支持 Windows。");

        var normalized = (mode ?? "").Trim().ToLowerInvariant();
        if (normalized is not ("auto" or "repair" or "existing"))
            throw new RequestFailure(400, "local-engine-mode", "请选择自动下载、修复安装或使用已有安装。");

        string? existing = null;
        if (normalized == "existing")
        {
            if (string.IsNullOrWhiteSpace(existingRoot))
                throw new RequestFailure(400, "local-engine-existing-required", "请选择 Audiveris 5.11.0 的安装目录。");
            existing = Path.GetFullPath(Environment.ExpandEnvironmentVariables(existingRoot.Trim()));
            if (existing.Length > 1000 || !Directory.Exists(existing))
                throw new RequestFailure(400, "local-engine-existing-missing", "这个目录不存在，请重新选择。");
        }

        string? proxyUrl = null;
        if (!string.IsNullOrWhiteSpace(proxy))
        {
            if (proxy.Length > 500 || !Uri.TryCreate(proxy.Trim(), UriKind.Absolute, out var parsed) || parsed.Scheme is not ("http" or "https"))
                throw new RequestFailure(400, "local-engine-proxy", "代理地址必须是 http:// 或 https:// 开头。");
            proxyUrl = parsed.GetLeftPart(UriPartial.Authority);
        }

        var manifestUrl = host.EngineManifestUrl.Trim();
        var manifestSha = host.EngineManifestSha256.Trim().ToLowerInvariant();
        if (manifestUrl.Length > 0)
        {
            if (!Uri.TryCreate(manifestUrl, UriKind.Absolute, out var parsedManifest) || parsedManifest.Scheme != Uri.UriSchemeHttps
                || !System.Text.RegularExpressions.Regex.IsMatch(manifestSha, "^[0-9a-f]{64}$"))
            {
                throw new RequestFailure(500, "local-engine-manifest-config", "本机引擎清单地址或摘要配置无效。");
            }
        }

        // 不执行配置或界面传入的任意脚本：只允许仓库 scripts/setup 下固定名称的引导脚本。
        var script = Path.GetFullPath(host.ResolveSetupScript(recognition.RepositoryRoot));
        var setupRoot = Path.GetFullPath(Path.Combine(recognition.RepositoryRoot, "scripts", "setup"));
        if (!RuntimePathGuard.IsWithin(script, setupRoot) ||
            !string.Equals(Path.GetFileName(script), "bootstrap-local-runtime.ps1", StringComparison.OrdinalIgnoreCase))
            throw new RequestFailure(500, "local-engine-script-invalid", "本机安装脚本不在允许的位置。");
        if (!File.Exists(script))
            throw new RequestFailure(500, "local-engine-script-missing", "本机安装脚本不存在，请重新安装应用。");
        var shellName = Path.GetFileName(host.PowerShell);
        if (!new[] { "pwsh", "pwsh.exe", "powershell", "powershell.exe" }.Contains(shellName, StringComparer.OrdinalIgnoreCase))
            throw new RequestFailure(500, "local-engine-shell-invalid", "本机安装只允许使用 PowerShell 7 或 Windows PowerShell。");

        Operation started;
        lock (gate)
        {
            if (operation is { State: "running" })
                throw new RequestFailure(409, "local-engine-busy", "已经有一个安装或修复动作正在进行。");
            started = new Operation(normalized);
            operation = started;
            cancellation = new CancellationTokenSource(TimeSpan.FromMinutes(20));
        }

        _ = Task.Run(() => RunAsync(started, script, existing, proxyUrl, manifestUrl, manifestSha, cancellation.Token));
        return View(started);
    }

    public LocalEngineOperationView? Get(string id)
    {
        lock (gate) return operation is not null && operation.Id == id ? View(operation) : null;
    }

    public LocalEngineOperationView Cancel(string id)
    {
        lock (gate)
        {
            if (operation is null || operation.Id != id) throw new RequestFailure(404, "local-engine-operation-missing", "找不到这个安装动作。");
            if (operation.State != "running") return View(operation);
            operation.State = "cancelling";
            operation.Message = "正在停止安装…";
            try { cancellation?.Cancel(); } catch (ObjectDisposedException) { }
            try { process?.Kill(entireProcessTree: true); } catch (InvalidOperationException) { }
            return View(operation);
        }
    }

    private async Task RunAsync(Operation current, string script, string? existing, string? proxy, string manifestUrl, string manifestSha, CancellationToken ct)
    {
        var output = new StringBuilder();
        try
        {
            var start = new ProcessStartInfo
            {
                FileName = host.PowerShell,
                WorkingDirectory = recognition.RepositoryRoot,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
            };
            if (proxy is not null)
            {
                start.Environment["HTTP_PROXY"] = proxy;
                start.Environment["HTTPS_PROXY"] = proxy;
            }
            start.ArgumentList.Add("-NoLogo");
            start.ArgumentList.Add("-NoProfile");
            start.ArgumentList.Add("-NonInteractive");
            start.ArgumentList.Add("-ExecutionPolicy");
            start.ArgumentList.Add("Bypass");
            start.ArgumentList.Add("-File");
            start.ArgumentList.Add(script);
            start.ArgumentList.Add("-RuntimeRoot");
            start.ArgumentList.Add(host.ResolveRuntimeRoot());
            start.ArgumentList.Add("-WithOpenCV");
            start.ArgumentList.Add("-ExpectedEngineVersion");
            start.ArgumentList.Add(host.ExpectedEngineVersion);
            if (manifestUrl.Length > 0)
            {
                start.ArgumentList.Add("-EngineManifestUrl");
                start.ArgumentList.Add(manifestUrl);
                start.ArgumentList.Add("-EngineManifestSha256");
                start.ArgumentList.Add(manifestSha);
            }
            if (current.Mode == "repair") start.ArgumentList.Add("-Force");
            if (current.Mode == "existing")
            {
                start.ArgumentList.Add("-ExistingEngineRoot");
                start.ArgumentList.Add(existing!);
            }

            using var child = new Process { StartInfo = start };
            lock (gate)
            {
                if (current.State == "cancelling") return;
                process = child;
                current.Progress = 15;
                current.Message = current.Mode == "existing" ? "正在检查已有 Audiveris…" : "正在准备本机识谱引擎…";
            }
            child.Start();
            var stdout = child.StandardOutput.ReadToEndAsync(ct);
            var stderr = child.StandardError.ReadToEndAsync(ct);
            try
            {
                await child.WaitForExitAsync(ct);
            }
            catch (OperationCanceledException)
            {
                try { child.Kill(entireProcessTree: true); } catch (InvalidOperationException) { }
                Finish(current, "cancelled", "安装已取消。", null);
                return;
            }

            var text = (await stdout) + Environment.NewLine + (await stderr);
            lock (gate) { output.Append(text.Length > 32000 ? text[^32000..] : text); }
            if (child.ExitCode != 0)
            {
                var failure = ReadFailure(text);
                Finish(current, "failed", "安装没有完成，请重试；如果反复失败，请查看本机日志。", failure.Code);
                return;
            }

            lock (gate) { current.Progress = 90; current.Message = "正在重新检查识谱依赖…"; }
            var status = engine.GetStatus();
            if (status.State == "ready")
                Finish(current, "succeeded", "本机识谱引擎已就绪。", null);
            else
                Finish(current, "failed", "安装脚本结束了，但依赖仍不完整，请重试修复。", "local-engine-incomplete");
        }
        catch (OperationCanceledException)
        {
            Finish(current, "cancelled", "安装已取消。", null);
        }
        catch (Exception exception)
        {
            logger.LogError("Local engine provisioning failed: {ExceptionDetail}", LogRedaction.Exception(exception));
            Finish(current, "failed", "无法启动本机安装脚本，请确认 PowerShell 7 已安装。", "local-engine-provision-failed");
        }
        finally
        {
            lock (gate)
            {
                process = null;
                cancellation?.Dispose();
                cancellation = null;
            }
        }
    }

    private void Finish(Operation current, string state, string message, string? code)
    {
        lock (gate)
        {
            if (current.State == "cancelled" && state != "cancelled") return;
            current.State = state;
            current.Message = message;
            current.ErrorCode = code;
            current.Progress = state == "succeeded" ? 100 : current.Progress;
            current.FinishedAt = DateTimeOffset.UtcNow;
        }
    }

    private static (string? Code, string? Message) ReadFailure(string text)
    {
        try
        {
            var start = text.LastIndexOf('{');
            var end = text.LastIndexOf('}');
            if (start >= 0 && end > start)
            {
                using var document = JsonDocument.Parse(text[start..(end + 1)]);
                var root = document.RootElement;
                var code = root.TryGetProperty("code", out var codeValue) ? codeValue.GetString() : null;
                return (string.IsNullOrWhiteSpace(code) ? "local-engine-provision-failed" : code, null);
            }
        }
        catch (JsonException) { }
        return ("local-engine-provision-failed", null);
    }

    private static LocalEngineOperationView View(Operation value) => new(
        value.Id, value.Mode, value.State, value.Progress, value.Message, value.ErrorCode, value.StartedAt, value.FinishedAt);

    private sealed class Operation(string mode)
    {
        public string Id { get; } = Guid.NewGuid().ToString("N");
        public string Mode { get; } = mode;
        public string State { get; set; } = "running";
        public int Progress { get; set; }
        public string Message { get; set; } = "正在启动安装…";
        public string? ErrorCode { get; set; }
        public DateTimeOffset StartedAt { get; } = DateTimeOffset.UtcNow;
        public DateTimeOffset? FinishedAt { get; set; }
    }
}
