using System.Text;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Exceptions;
using MusicRecognition.Application.Serialization;
using MusicRecognition.Domain.ValueObjects;
using MusicRecognition.Infrastructure.Configuration;
using MusicRecognition.Infrastructure.Recognition;
using MusicRecognition.Infrastructure.Storage;

namespace MusicRecognition.Agent;

// 本地 Agent 主循环：注册设备、领取租约、下载原谱、运行本地工具链、上传并完成。
// 服务器只保存任务状态和哈希，数据库、原谱路径和工具链都留在本机。
public sealed class AgentHost
{
    private readonly AgentCliOptions options;
    private readonly LocalRuntime runtime;
    private readonly RecognitionOptions recognition;
    private readonly LocalEngineHost local;
    private readonly AgentClient client;
    private AgentState state = null!;

    public AgentHost(AgentCliOptions options)
    {
        this.options = options;
        runtime = LocalRuntime.Load(options.RuntimeRoot);
        recognition = runtime.CreateOptions(options);
        var repository = new LocalScoreRepository();
        var storage = new FileStorage(recognition, new ConsoleLogger<FileStorage>("storage"));
        var engine = new ToolEngine(recognition, storage, new ConsoleLogger<ToolEngine>("tool"), repository, new LocalSettingsStore());
        local = new LocalEngineHost(engine, recognition, repository);
        client = new AgentClient(options.ServerUrl);
    }

    public async Task RunAsync(CancellationToken ct)
    {
        var check = new RecognitionRuntime(recognition, new ConsoleLogger<RecognitionRuntime>("runtime"));
        await check.ValidateAsync(ct);
        state = AgentState.Load(options.StateDirectory) ?? await RegisterAsync(ct);
        if (!string.Equals(state.ServerUrl, options.ServerUrl, StringComparison.OrdinalIgnoreCase))
            state = await RegisterAsync(ct);
        Console.WriteLine($"[agent] device {state.DeviceId} ({state.Name}) connected to {options.ServerUrl}");

        while (true)
        {
            ct.ThrowIfCancellationRequested();
            AgentTaskSummary[] tasks;
            try
            {
                tasks = await AuthorizedAsync(token => client.ListTasksAsync(token, 4, ct), ct);
            }
            catch (AgentApiException e) when (e.Status is 401)
            {
                state = await RegisterAsync(ct);
                continue;
            }
            if (tasks.Length == 0)
            {
                if (options.Once) return;
                await DelayAsync(ct);
                continue;
            }

            var claimed = false;
            foreach (var summary in tasks)
            {
                AgentTaskManifest manifest;
                try
                {
                    manifest = await AuthorizedAsync(token => client.ClaimAsync(token, summary.TaskId, ct), ct);
                }
                catch (AgentApiException e) when (e.Status is 409 or 404)
                {
                    continue;
                }
                claimed = true;
                await ExecuteAsync(manifest, ct);
                if (options.Once) return;
            }
            if (!claimed) await DelayAsync(ct);
        }
    }

    private async Task ExecuteAsync(AgentTaskManifest manifest, CancellationToken ct)
    {
        var taskId = manifest.TaskId;
        var work = Path.Combine(options.Workspace, taskId.ToString("N"), manifest.Lease.ClaimCount.ToString());
        if (Directory.Exists(work)) Directory.Delete(work, recursive: true);
        Directory.CreateDirectory(work);
        var extension = manifest.Extension.StartsWith('.') ? manifest.Extension.ToLowerInvariant() : "." + manifest.Extension.ToLowerInvariant();
        var sourcePath = Path.Combine(work, "source" + extension);
        Console.WriteLine($"[agent] claimed {taskId} ({manifest.FileName}), lease {manifest.Lease.ExpiresAt:O}, claim {manifest.Lease.ClaimCount}");

        try
        {
            await client.DownloadSourceAsync(state.Token, manifest.Lease.Token, manifest, sourcePath, ct);
        }
        catch (AgentApiException e)
        {
            await ReportFailureAsync(manifest, e.Code ?? "upload-failed", "Source download failed: " + e.Message, ct);
            return;
        }

        using var taskCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        var heartbeatError = "";
        var heartbeatDetail = "";
        var heartbeat = Task.Run(async () =>
        {
            try
            {
                while (!taskCts.IsCancellationRequested)
                {
                    await Task.Delay(TimeSpan.FromSeconds(Math.Max(5, manifest.Lease.HeartbeatSeconds)), taskCts.Token);
                    var view = await client.HeartbeatAsync(state.Token, manifest.Lease.Token, taskId, taskCts.Token);
                    if (view.CancelRequested)
                    {
                        heartbeatError = "agent-cancelled";
                        taskCts.Cancel();
                        return;
                    }
                }
            }
            catch (OperationCanceledException) { }
            catch (Exception e)
            {
                heartbeatError = "agent-offline";
                heartbeatDetail = e.Message;
                taskCts.Cancel();
            }
        }, CancellationToken.None);

        try
        {
            var snapshot = await local.ProcessAsync(manifest, sourcePath, taskCts.Token);
            taskCts.Token.ThrowIfCancellationRequested();
            var artifacts = new Dictionary<string, string>(StringComparer.Ordinal)
            {
                ["snapshot.json"] = await WriteSnapshotAsync(work, snapshot, taskCts.Token),
                ["annotations.json"] = local.PathFor(taskId, "revisions/1/annotations.json"),
                ["metrics.json"] = local.PathFor(taskId, "revisions/1/metrics.json"),
                ["annotated.pdf"] = local.PathFor(taskId, "revisions/1/annotated.pdf"),
                ["score.mxl"] = local.PathFor(taskId, "raw/score.mxl")
            };
            foreach (var spec in manifest.Artifacts)
            {
                if (!artifacts.TryGetValue(spec.Name, out var path) || !File.Exists(path))
                    throw new ToolFailure("artifact-missing", "Required artifact is missing: " + spec.Name);
                var receipt = await client.UploadArtifactAsync(state.Token, manifest.Lease.Token, taskId, spec.Name, path, taskCts.Token);
                Console.WriteLine($"[agent] uploaded {receipt.Name} ({receipt.SizeBytes} bytes, {receipt.Sha256[..12]})");
            }
            var completion = await client.CompleteAsync(state.Token, manifest.Lease.Token, taskId, taskCts.Token);
            Console.WriteLine($"[agent] completed {taskId}, state {completion.State}, revision {completion.Revision}");
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            Console.WriteLine($"[agent] stopped while processing {taskId}; the lease will expire on the server");
        }
        catch (OperationCanceledException)
        {
            var code = heartbeatError == "agent-cancelled" ? "agent-cancelled" : "agent-offline";
            var detail = string.IsNullOrWhiteSpace(heartbeatDetail) ? "Local processing was cancelled." : heartbeatDetail;
            await ReportFailureAsync(manifest, code, detail, ct);
        }
        catch (ToolFailure e)
        {
            var code = e.Code == "processing-timeout" ? "agent-timeout" : e.Code;
            await ReportFailureAsync(manifest, code, e.Message, ct);
        }
        catch (AgentApiException e)
        {
            await ReportFailureAsync(manifest, e.Code ?? "upload-failed", e.Message, ct);
        }
        catch (Exception e)
        {
            await ReportFailureAsync(manifest, "agent-failed", e.Message, ct);
        }
        finally
        {
            taskCts.Cancel();
            try { await heartbeat; } catch (OperationCanceledException) { }
        }
    }

    private static async Task<string> WriteSnapshotAsync(string work, ScoreSnapshot snapshot, CancellationToken ct)
    {
        var path = Path.Combine(work, "snapshot.json");
        var json = "{" + (char)34 + "score" + (char)34 + ":" + ScoreJson.Write(snapshot) + "}";
        await File.WriteAllTextAsync(path, json, new UTF8Encoding(false), ct);
        return path;
    }

    private async Task ReportFailureAsync(AgentTaskManifest manifest, string code, string message, CancellationToken ct)
    {
        if (ct.IsCancellationRequested) return;
        try
        {
            var view = await AuthorizedAsync(token => client.FailAsync(token, manifest.Lease.Token, manifest.TaskId, code, message, ct), ct);
            Console.WriteLine($"[agent] reported {code} for {manifest.TaskId}; server state {view.State}");
        }
        catch (Exception e)
        {
            Console.Error.WriteLine($"[agent] could not report failure for {manifest.TaskId}: {e.Message}");
        }
    }

    private async Task<AgentState> RegisterAsync(CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(options.EnrollmentToken))
            throw new InvalidOperationException("No device credential is cached and --enrollment-token is empty.");
        var credential = await client.RegisterAsync(options.EnrollmentToken,
            new AgentRegistrationRequest(options.Name, options.Owner, runtime.EngineVersion, "windows-x64"), ct);
        var state = new AgentState(options.ServerUrl, credential.DeviceId, credential.Token, options.Name, options.Owner);
        state.Save(options.StateDirectory);
        Console.WriteLine($"[agent] registered device {state.DeviceId} ({options.Name})");
        return state;
    }

    private async Task<T> AuthorizedAsync<T>(Func<string, Task<T>> action, CancellationToken ct)
    {
        try
        {
            return await action(state.Token);
        }
        catch (AgentApiException e) when (e.Status == 401)
        {
            state = await RegisterAsync(ct);
            return await action(state.Token);
        }
    }

    private async Task DelayAsync(CancellationToken ct)
    {
        try { await Task.Delay(TimeSpan.FromSeconds(options.IntervalSeconds), ct); }
        catch (OperationCanceledException) { }
    }
}
