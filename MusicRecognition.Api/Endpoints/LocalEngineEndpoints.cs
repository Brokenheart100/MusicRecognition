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

        group.MapGet("", (HttpContext context, LocalHostOptions host, LocalEngineService engine) =>
        {
            RequireLocal(context, host);
            return Results.Ok(engine.GetStatus());
        }).WithName("GetLocalEngine").Produces<LocalEngineStatusView>(200);

        group.MapDelete("", (HttpContext context, LocalHostOptions host, LocalEngineService engine, LocalEngineProvisioner provisioner) =>
        {
            RequireLocal(context, host);
            if (provisioner.IsRunning)
                throw new RequestFailure(409, "local-engine-busy", "安装或修复正在进行，请完成后再删除。");
            return Results.Ok(engine.DeleteEngine());
        }).WithName("DeleteLocalEngine").Produces<LocalEngineStatusView>(200).ProducesProblem(409);

        group.MapPost("/recheck", (HttpContext context, LocalHostOptions host, LocalEngineService engine) =>
        {
            RequireLocal(context, host);
            return Results.Ok(engine.GetStatus());
        }).WithName("RecheckLocalEngine").Produces<LocalEngineStatusView>(200);

        group.MapPost("/provision", (LocalEngineProvisionRequest request, HttpContext context, LocalHostOptions host, LocalEngineProvisioner provisioner) =>
        {
            RequireLocal(context, host);
            return Results.Accepted(value: provisioner.Start(request.Mode, request.ExistingRoot, request.Proxy));
        }).WithName("ProvisionLocalEngine").Produces<LocalEngineOperationView>(202);

        group.MapGet("/storage", (HttpContext context, LocalHostOptions host, LocalEngineService engine) =>
        {
            RequireLocal(context, host);
            return Results.Ok(engine.GetStorage());
        }).WithName("GetLocalEngineStorage").Produces<LocalEngineStorageView>(200);

        group.MapPost("/storage/cleanup", (LocalEngineCleanupRequest request, HttpContext context, LocalHostOptions host, LocalEngineService engine) =>
        {
            RequireLocal(context, host);
            return Results.Ok(engine.Cleanup(request));
        }).WithName("CleanupLocalEngineStorage").Produces<LocalEngineStorageView>(200);

        group.MapGet("/provision/{id}", (string id, HttpContext context, LocalHostOptions host, LocalEngineProvisioner provisioner) =>
        {
            RequireLocal(context, host);
            var operation = provisioner.Get(id) ?? throw new RequestFailure(404, "local-engine-operation-missing", "找不到这个安装动作。");
            return Results.Ok(operation);
        }).WithName("GetLocalEngineProvision").Produces<LocalEngineOperationView>(200);

        group.MapPost("/provision/{id}/cancel", (string id, HttpContext context, LocalHostOptions host, LocalEngineProvisioner provisioner) =>
        {
            RequireLocal(context, host);
            return Results.Ok(provisioner.Cancel(id));
        }).WithName("CancelLocalEngineProvision").Produces<LocalEngineOperationView>(200);
    }

    private static void RequireLocal(HttpContext context, LocalHostOptions host)
    {
        if (!host.Enabled) throw new RequestFailure(404, "local-engine-disabled", "本机引擎管理未启用。");
        var remote = context.Connection.RemoteIpAddress;
        if (remote is null || !IPAddress.IsLoopback(remote))
            throw new RequestFailure(403, "local-engine-local-only", "本机引擎只能在这台电脑上管理。");
    }
}
