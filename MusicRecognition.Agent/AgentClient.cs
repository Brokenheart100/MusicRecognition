using System.Net;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Serialization;

namespace MusicRecognition.Agent;

// 与服务器 /api/agent 的 HTTP 客户端。所有请求都只带短期设备令牌和租约令牌，不接触数据库。
public sealed class AgentClient(string serverUrl)
{
    private static readonly JsonSerializerOptions Json = new(ScoreJson.Options);
    private readonly HttpClient http = new()
    {
        BaseAddress = new Uri(serverUrl.TrimEnd('/') + "/"),
        Timeout = TimeSpan.FromMinutes(10)
    };

    public async Task<AgentDeviceCredential> RegisterAsync(string enrollmentToken, AgentRegistrationRequest request, CancellationToken ct)
    {
        using var message = new HttpRequestMessage(HttpMethod.Post, "api/agent/devices")
        {
            Content = JsonContent.Create(request, options: Json)
        };
        message.Headers.TryAddWithoutValidation("X-Agent-Enrollment", enrollmentToken);
        using var response = await http.SendAsync(message, ct);
        return await ReadAsync<AgentDeviceCredential>(response, ct);
    }

    public async Task<AgentTaskSummary[]> ListTasksAsync(string deviceToken, int limit, CancellationToken ct)
    {
        using var message = Request(HttpMethod.Get, $"api/agent/tasks?limit={limit}", deviceToken);
        using var response = await http.SendAsync(message, HttpCompletionOption.ResponseHeadersRead, ct);
        return await ReadAsync<AgentTaskSummary[]>(response, ct);
    }

    public async Task<AgentTaskManifest> ClaimAsync(string deviceToken, Guid taskId, CancellationToken ct)
    {
        using var message = Request(HttpMethod.Post, $"api/agent/tasks/{taskId}/claims", deviceToken);
        using var response = await http.SendAsync(message, HttpCompletionOption.ResponseHeadersRead, ct);
        return await ReadAsync<AgentTaskManifest>(response, ct);
    }

    public async Task<AgentHeartbeatView> HeartbeatAsync(string deviceToken, string leaseToken, Guid taskId, CancellationToken ct)
    {
        using var message = Request(HttpMethod.Post, $"api/agent/tasks/{taskId}/heartbeats", deviceToken, leaseToken);
        using var response = await http.SendAsync(message, HttpCompletionOption.ResponseHeadersRead, ct);
        return await ReadAsync<AgentHeartbeatView>(response, ct);
    }

    public async Task DownloadSourceAsync(string deviceToken, string leaseToken, AgentTaskManifest manifest, string destination, CancellationToken ct)
    {
        using var message = Request(HttpMethod.Get, $"api/agent/tasks/{manifest.TaskId}/source", deviceToken, leaseToken);
        using var response = await http.SendAsync(message, HttpCompletionOption.ResponseHeadersRead, ct);
        if (!response.IsSuccessStatusCode) throw await AgentApiException.FromResponseAsync(response, ct);
        Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
        await using (var file = File.Create(destination))
            await response.Content.CopyToAsync(file, ct);
        var info = new FileInfo(destination);
        if (manifest.Source.SizeBytes > 0 && info.Length != manifest.Source.SizeBytes)
            throw new AgentApiException(0, "source-size-mismatch", $"Downloaded {info.Length} bytes, expected {manifest.Source.SizeBytes}.");
        var hash = await Sha256Async(destination, ct);
        if (!string.Equals(hash, manifest.Source.Sha256, StringComparison.OrdinalIgnoreCase))
            throw new AgentApiException(0, "source-hash-mismatch", "Downloaded source SHA-256 does not match the manifest.");
    }

    public async Task<AgentArtifactReceipt> UploadArtifactAsync(string deviceToken, string leaseToken, Guid taskId, string name, string path, CancellationToken ct)
    {
        var bytes = await File.ReadAllBytesAsync(path, ct);
        var hash = Convert.ToHexString(SHA256.HashData(bytes));
        using var message = Request(HttpMethod.Put, $"api/agent/tasks/{taskId}/artifacts/{Uri.EscapeDataString(name)}", deviceToken, leaseToken);
        message.Content = new ByteArrayContent(bytes);
        message.Content.Headers.ContentType = new System.Net.Http.Headers.MediaTypeHeaderValue("application/octet-stream");
        message.Content.Headers.ContentLength = bytes.Length;
        message.Headers.TryAddWithoutValidation("X-Content-SHA256", hash);
        using var response = await http.SendAsync(message, HttpCompletionOption.ResponseHeadersRead, ct);
        return await ReadAsync<AgentArtifactReceipt>(response, ct);
    }

    public async Task<AgentCompletionView> CompleteAsync(string deviceToken, string leaseToken, Guid taskId, CancellationToken ct)
    {
        using var message = Request(HttpMethod.Post, $"api/agent/tasks/{taskId}/completions", deviceToken, leaseToken);
        using var response = await http.SendAsync(message, HttpCompletionOption.ResponseHeadersRead, ct);
        return await ReadAsync<AgentCompletionView>(response, ct);
    }

    public async Task<AgentFailureView> FailAsync(string deviceToken, string leaseToken, Guid taskId, string code, string? message, CancellationToken ct)
    {
        using var request = Request(HttpMethod.Post, $"api/agent/tasks/{taskId}/failures", deviceToken, leaseToken);
        request.Content = JsonContent.Create(new AgentFailureRequest(code, message), options: Json);
        using var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct);
        return await ReadAsync<AgentFailureView>(response, ct);
    }

    public static async Task<string> Sha256Async(string path, CancellationToken ct)
    {
        await using var stream = File.OpenRead(path);
        return Convert.ToHexString(await SHA256.HashDataAsync(stream, ct));
    }

    private static HttpRequestMessage Request(HttpMethod method, string path, string? deviceToken, string? leaseToken = null)
    {
        var request = new HttpRequestMessage(method, path);
        if (!string.IsNullOrWhiteSpace(deviceToken)) request.Headers.TryAddWithoutValidation("X-Agent-Token", deviceToken);
        if (!string.IsNullOrWhiteSpace(leaseToken)) request.Headers.TryAddWithoutValidation("X-Agent-Lease", leaseToken);
        return request;
    }

    private static async Task<T> ReadAsync<T>(HttpResponseMessage response, CancellationToken ct)
    {
        if (!response.IsSuccessStatusCode) throw await AgentApiException.FromResponseAsync(response, ct);
        var body = await response.Content.ReadAsStringAsync(ct);
        if (string.IsNullOrWhiteSpace(body))
            throw new AgentApiException((int)response.StatusCode, "empty-response", "Server returned an empty response.");
        return JsonSerializer.Deserialize<T>(body, Json)
               ?? throw new AgentApiException((int)response.StatusCode, "invalid-response", "Server returned an invalid response.");
    }
}

public sealed class AgentApiException : Exception
{
    public AgentApiException(int status, string? code, string message) : base(message)
    {
        Status = status; Code = code;
    }
    public int Status { get; }
    public string? Code { get; }

    public static async Task<AgentApiException> FromResponseAsync(HttpResponseMessage response, CancellationToken ct)
    {
        var body = await response.Content.ReadAsStringAsync(ct);
        var code = response.StatusCode == HttpStatusCode.Unauthorized ? "unauthorized" : null;
        var message = body;
        try
        {
            using var document = JsonDocument.Parse(body);
            var root = document.RootElement;
            if (root.TryGetProperty("title", out var title)) code = title.GetString();
            if (root.TryGetProperty("detail", out var detail) && !string.IsNullOrWhiteSpace(detail.GetString())) message = detail.GetString()!;
        }
        catch (JsonException) { }
        if (string.IsNullOrWhiteSpace(message)) message = response.ReasonPhrase ?? "Agent API request failed.";
        return new AgentApiException((int)response.StatusCode, code, message);
    }
}
