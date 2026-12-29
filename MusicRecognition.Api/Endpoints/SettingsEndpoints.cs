using System.Net;
using MusicRecognition.Api.Contracts.Requests;
using MusicRecognition.Api.Contracts.Responses;
using MusicRecognition.Application.Exceptions;
using MusicRecognition.Application.Interfaces;
using MusicRecognition.Application.Models;

namespace MusicRecognition.Api.Endpoints;

// 本机管理设置接口：保存谱号模型复核与漏认扫描的开关、接口地址、模型名和密钥。
// 这里没有登录体系，所以只允许回环地址访问：远程浏览器不能读，也不能把已有密钥导走。
// 前端通过 Nuxt 的服务端代理访问；代理自己也要做同样的本机检查。
internal static class SettingsEndpoints
{
    private const int MaxBaseUrlLength = 500;
    private const int MaxModelLength = 100;
    private const int MaxApiKeyLength = 4096;
    private const int MaxSessionLength = 200;

    public static void MapSettingsEndpoints(this IEndpointRouteBuilder endpoints)
    {
        // 设置只有两组操作：读当前配置、保存新配置；不提供“查看密钥”的接口。
        var settings = endpoints.MapGroup("/api/settings").WithTags("Settings")
            .ProducesProblem(400).ProducesProblem(403).ProducesProblem(500);

        // 读取设置；从未保存过时返回关闭状态和空字段，让界面能正常显示初始值。
        settings.MapGet("/recognition", async (HttpContext context, IRecognitionSettingsStore store, CancellationToken ct) =>
        {
            RequireLocal(context);
            var stored = await store.ReadAsync(ct);
            return Results.Ok(View(stored ?? new RecognitionSettings(false, "", "", "", "")));
        }).WithName("GetRecognitionSettings").Produces<RecognitionSettingsView>(200);

        // 保存设置：先在服务端把新旧值合并、校验，再原子写入文件。
        // 密钥留空代表“不修改”，所以界面上重复保存不会把密钥擦掉；要删除必须显式清除。
        settings.MapPut("/recognition", async (RecognitionSettingsUpdate update, HttpContext context, IRecognitionSettingsStore store, CancellationToken ct) =>
        {
            RequireLocal(context);
            var current = await store.ReadAsync(ct);
            if (update.ClearApiKey && !string.IsNullOrWhiteSpace(update.ApiKey))
                throw new RequestFailure(400, "settings-key-conflict", "不能同时提交新密钥和清除密钥，请只选一种。");

            var baseUrl = NormalizeBaseUrl(update.BaseUrl ?? current?.BaseUrl);
            var model = NormalizeText(update.Model ?? current?.Model, "settings-model", "模型名", MaxModelLength);
            var session = NormalizeText(update.Session ?? current?.Session, "settings-session", "会话标记", MaxSessionLength);
            var apiKey = update.ClearApiKey
                ? ""
                : string.IsNullOrWhiteSpace(update.ApiKey) ? current?.ApiKey ?? "" : update.ApiKey.Trim();
            if (apiKey.Length > MaxApiKeyLength)
                throw new RequestFailure(400, "settings-api-key", "API 密钥太长，请检查是否粘贴了整段内容。");
            if (update.Enabled && (baseUrl.Length == 0 || model.Length == 0 || apiKey.Length == 0))
                throw new RequestFailure(400, "settings-incomplete", "开启谱号模型复核前，请填写接口地址、模型名和 API 密钥。");

            // 旧前端不提交漏认扫描/辅助漏音扫描字段时保留原值；新前端显式提交 true/false。
            var scanMissedClefs = update.ScanMissedClefs ?? current?.ScanMissedClefs ?? false;
            var auxiliaryNoteScan = update.AuxiliaryNoteScan ?? current?.AuxiliaryNoteScan ?? false;
            var saved = new RecognitionSettings(update.Enabled, baseUrl, apiKey, model, session, scanMissedClefs, auxiliaryNoteScan);
            await store.SaveAsync(saved, ct);
            return Results.Ok(View(saved));
        }).WithName("UpdateRecognitionSettings").Produces<RecognitionSettingsView>(200);
    }

    // 只允许本机回环访问；代理或容器转发的请求会带非回环地址，在这里被拒绝。
    private static void RequireLocal(HttpContext context)
    {
        var remote = context.Connection.RemoteIpAddress;
        if (remote is null || !IPAddress.IsLoopback(remote))
            throw new RequestFailure(403, "settings-local-only", "谱号模型设置只能在本机修改，请直接在运行 API 的电脑上操作。");
    }

    // 接口地址必须是可访问的绝对 http/https 地址；http 只允许本机，避免密钥明文走网络。
    private static string NormalizeBaseUrl(string? value)
    {
        var text = value?.Trim() ?? "";
        if (text.Length == 0) return "";
        if (text.Length > MaxBaseUrlLength)
            throw new RequestFailure(400, "settings-base-url", "接口地址太长。");
        if (!Uri.TryCreate(text, UriKind.Absolute, out var uri) ||
            (uri.Scheme != Uri.UriSchemeHttp && uri.Scheme != Uri.UriSchemeHttps) || string.IsNullOrWhiteSpace(uri.Host))
            throw new RequestFailure(400, "settings-base-url", "接口地址必须是完整的 http:// 或 https:// 地址。");
        if (uri.Scheme == Uri.UriSchemeHttp && !IsLoopbackHost(uri.Host))
            throw new RequestFailure(400, "settings-base-url", "只有本机地址可以使用 http，其他地址请使用 https。");
        return text;
    }

    // 模型名、会话标记这类纯文本只做长度限制，不限制字符内容。
    private static string NormalizeText(string? value, string code, string label, int maxLength)
    {
        var text = value?.Trim() ?? "";
        if (text.Length > maxLength) throw new RequestFailure(400, code, $"{label}太长，最多 {maxLength} 个字符。");
        return text;
    }

    private static bool IsLoopbackHost(string host)
    {
        if (host.Equals("localhost", StringComparison.OrdinalIgnoreCase)) return true;
        return IPAddress.TryParse(host, out var address) && IPAddress.IsLoopback(address);
    }

    private static RecognitionSettingsView View(RecognitionSettings settings) =>
        new(settings.Enabled, settings.BaseUrl, settings.Model, settings.HasApiKey, settings.Session, true, settings.ScanMissedClefs, settings.AuxiliaryNoteScan);
}
