using Microsoft.AspNetCore.Mvc;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Infrastructure.Agents;

namespace MusicRecognition.Api.Endpoints;

// 本地 Agent 的 HTTP 协调接口：注册、列出任务、领取租约、心跳、下载原谱、上传产物、完成和失败。
// 这些接口只通过 HTTP 访问，不把服务器数据库或内部文件路径交给 Agent。
internal static class AgentEndpoints
{
    public static void MapAgentEndpoints(this IEndpointRouteBuilder endpoints)
    {
        var agent = endpoints.MapGroup("/api/agent").WithTags("Agent")
            .ProducesProblem(400).ProducesProblem(401).ProducesProblem(404).ProducesProblem(409)
            .ProducesProblem(413).ProducesProblem(422).ProducesProblem(429).ProducesProblem(503);

        // 设备注册：共享注册令牌只用于建立身份，返回的设备令牌只出现这一次。
        agent.MapPost("/devices", async (AgentRegistrationRequest request, [FromHeader(Name = "X-Agent-Enrollment")] string? enrollment,
            AgentCoordinationService service, CancellationToken ct) =>
        {
            var credential = await service.RegisterAsync(request, enrollment, ct);
            return TypedResults.Created("/api/agent/devices/" + credential.DeviceId, credential);
        }).WithName("RegisterAgentDevice").WithSummary("Register a local recognition agent with the server enrollment token.");

        agent.MapGet("/tasks", async ([FromHeader(Name = "X-Agent-Token")] string? deviceToken, int? limit,
            AgentCoordinationService service, CancellationToken ct) =>
        {
            var device = await service.AuthenticateAsync(deviceToken, ct);
            return TypedResults.Ok(await service.ListTasksAsync(device, limit ?? 10, ct));
        }).WithName("ListAgentTasks").WithSummary("List queued single-page recognition tasks that are available to agents.");

        agent.MapPost("/tasks/{id:guid}/claims", async (Guid id, [FromHeader(Name = "X-Agent-Token")] string? deviceToken,
            AgentCoordinationService service, CancellationToken ct) =>
        {
            var device = await service.AuthenticateAsync(deviceToken, ct);
            return TypedResults.Ok(await service.ClaimAsync(device, id, ct));
        }).WithName("ClaimAgentTask").WithSummary("Atomically claim a queued task and receive a short-lived lease.");

        agent.MapPost("/tasks/{id:guid}/heartbeats", async (Guid id, [FromHeader(Name = "X-Agent-Token")] string? deviceToken,
            [FromHeader(Name = "X-Agent-Lease")] string? leaseToken, AgentCoordinationService service, CancellationToken ct) =>
        {
            var device = await service.AuthenticateAsync(deviceToken, ct);
            return TypedResults.Ok(await service.HeartbeatAsync(device, id, leaseToken, ct));
        }).WithName("HeartbeatAgentTask").WithSummary("Extend a lease and discover a server-side cancellation.");

        agent.MapGet("/tasks/{id:guid}/source", async (Guid id, [FromHeader(Name = "X-Agent-Token")] string? deviceToken,
            [FromHeader(Name = "X-Agent-Lease")] string? leaseToken, AgentCoordinationService service, CancellationToken ct) =>
        {
            var device = await service.AuthenticateAsync(deviceToken, ct);
            var file = await service.SourceAsync(device, id, leaseToken, ct);
            return TypedResults.PhysicalFile(file.Path, file.ContentType, file.DownloadName, enableRangeProcessing: true);
        }).WithName("GetAgentTaskSource").WithSummary("Download the task source while holding a valid lease.");

        // 原始请求体上传：Content-Length、X-Content-SHA256 和服务器端大小上限三重校验。
        agent.MapPut("/tasks/{id:guid}/artifacts/{name}", async (Guid id, string name, HttpRequest request,
            [FromHeader(Name = "X-Agent-Token")] string? deviceToken, [FromHeader(Name = "X-Agent-Lease")] string? leaseToken,
            [FromHeader(Name = "X-Content-SHA256")] string? sha256, AgentCoordinationService service, CancellationToken ct) =>
        {
            var device = await service.AuthenticateAsync(deviceToken, ct);
            var receipt = await service.UploadArtifactAsync(device, id, leaseToken, name, request.Body, request.ContentLength, sha256, ct);
            return TypedResults.Ok(receipt);
        }).WithName("UploadAgentArtifact").WithSummary("Upload one validated artifact to the server staging area.");

        agent.MapPost("/tasks/{id:guid}/completions", async (Guid id, [FromHeader(Name = "X-Agent-Token")] string? deviceToken,
            [FromHeader(Name = "X-Agent-Lease")] string? leaseToken, AgentCoordinationService service, CancellationToken ct) =>
        {
            var device = await service.AuthenticateAsync(deviceToken, ct);
            return TypedResults.Ok(await service.CompleteAsync(device, id, leaseToken, ct));
        }).WithName("CompleteAgentTask").WithSummary("Validate uploaded artifacts and publish the server revision.");

        agent.MapPost("/tasks/{id:guid}/failures", async (Guid id, AgentFailureRequest request,
            [FromHeader(Name = "X-Agent-Token")] string? deviceToken, [FromHeader(Name = "X-Agent-Lease")] string? leaseToken,
            AgentCoordinationService service, CancellationToken ct) =>
        {
            var device = await service.AuthenticateAsync(deviceToken, ct);
            return TypedResults.Ok(await service.FailAsync(device, id, leaseToken, request, ct));
        }).WithName("FailAgentTask").WithSummary("Report a classified failure and either retry or fail the task.");
    }
}