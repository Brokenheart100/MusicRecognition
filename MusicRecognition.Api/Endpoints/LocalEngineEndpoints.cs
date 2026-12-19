using System.Diagnostics;
using System.Net;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Exceptions;
using MusicRecognition.Infrastructure.Configuration;
using MusicRecognition.Infrastructure.Local;

namespace MusicRecognition.Api.Endpoints;

// 本机引擎管理接口：只在本机运行器开启、且请求来自回环地址时可用。
// 服务器部署不会暴露这些接口，浏览器也拿不到安装路径。
internal static class LocalEngineEndpoints
{
    public static void MapLocalEngineEndpoints(this IEndpointRouteBuilder endpoints)
    {
        var group = endpoints.MapGroup("/api/local/engine").WithTags("LocalEngine")
            .ProducesProblem(403).ProducesProblem(404).ProducesProblem(500);
        // 功能关闭或非本机请求时直接返回 ProblemDetails，不抛异常：
        // 前端启动时会探测这个接口，默认关闭下的 404 是预期能力检测，不应反复刷错误日志。
        group.AddEndpointFilter(async (context, next) =>
        {
            var http = context.HttpContext;
            var host = http.RequestServices.GetRequiredService<LocalHostOptions>();
            if (!host.Enabled)
                return ProblemResult(http, 404, "local-engine-disabled", "本机引擎管理未启用。");
            var remote = http.Connection.RemoteIpAddress;
            if (remote is null || !IPAddress.IsLoopback(remote))
                return ProblemResult(http, 403, "local-engine-local-only", "本机引擎只能在这台电脑上管理。");
            return await next(context);
        });

        group.MapGet("", (LocalEngineService engine) => Results.Ok(engine.GetStatus()))
            .WithName("GetLocalEngine").Produces<LocalEngineStatusView>(200);

        group.MapDelete("", (LocalEngineService engine, LocalEngineProvisioner provisioner) =>
        {
            if (provisioner.IsRunning)
                throw new RequestFailure(409, "local-engine-busy", "安装或修复正在进行，请完成后再删除。");
            return Results.Ok(engine.DeleteEngine());
        }).WithName("DeleteLocalEngine").Produces<LocalEngineStatusView>(200).ProducesProblem(409);

        group.MapPost("/recheck", (LocalEngineService engine) => Results.Ok(engine.GetStatus()))
            .WithName("RecheckLocalEngine").Produces<LocalEngineStatusView>(200);

        group.MapPost("/provision", (LocalEngineProvisionRequest request, LocalEngineProvisioner provisioner) =>
        {
            return Results.Accepted(value: provisioner.Start(request.Mode, request.ExistingRoot, request.Proxy));
        }).WithName("ProvisionLocalEngine").Produces<LocalEngineOperationView>(202);

        group.MapGet("/storage", (LocalEngineService engine) => Results.Ok(engine.GetStorage()))
            .WithName("GetLocalEngineStorage").Produces<LocalEngineStorageView>(200);

        group.MapPost("/storage/cleanup", (LocalEngineCleanupRequest request, LocalEngineService engine) =>
        {
            return Results.Ok(engine.Cleanup(request));
        }).WithName("CleanupLocalEngineStorage").Produces<LocalEngineStorageView>(200);

        group.MapGet("/provision/{id}", (string id, LocalEngineProvisioner provisioner) =>
        {
            var operation = provisioner.Get(id) ?? throw new RequestFailure(404, "local-engine-operation-missing", "找不到这个安装动作。");
            return Results.Ok(operation);
        }).WithName("GetLocalEngineProvision").Produces<LocalEngineOperationView>(200);

        group.MapPost("/provision/{id}/cancel", (string id, LocalEngineProvisioner provisioner) =>
        {
            return Results.Ok(provisioner.Cancel(id));
        }).WithName("CancelLocalEngineProvision").Produces<LocalEngineOperationView>(200);
    }

    private static IResult ProblemResult(HttpContext context, int status, string title, string detail)
    {
        var traceId = Activity.Current?.Id ?? context.TraceIdentifier;
        return Results.Problem(statusCode: status, title: title, detail: detail,
            extensions: new Dictionary<string, object?> { ["traceId"] = traceId });
    }
}
