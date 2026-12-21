using MusicRecognition.Agent;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Enums;
using MusicRecognition.Infrastructure.Recognition;
using MusicRecognition.Application.Serialization;
using Xunit;

public sealed class AgentManifestCompatibilityTests
{
    private const string LegacyManifestJson = """
        {
          "taskId": "11111111-1111-1111-1111-111111111111",
          "fileName": "piano.pdf",
          "extension": ".pdf",
          "source": { "path": "/api/agent/tasks/11111111-1111-1111-1111-111111111111/source", "sha256": "ABCDEF", "sizeBytes": 123 },
          "expectedEngine": "Audiveris 5.11.0",
          "preprocessing": "none",
          "musicFamily": "auto",
          "lease": { "token": "lease-token", "expiresAt": "2026-12-20T12:00:00+00:00", "heartbeatSeconds": 10, "claimCount": 1 },
          "artifacts": [ { "name": "snapshot.json", "maxBytes": 1024 } ]
        }
        """;

    [Fact]
    public void Old_server_manifest_without_engine_kind_defaults_to_audiveris()
    {
        var manifest = ScoreJson.Read<AgentTaskManifest>(LegacyManifestJson);
        Assert.Equal("Audiveris", manifest.EngineKind);
        Assert.Equal(RecognitionEngineKind.Audiveris, AgentEngineKinds.Parse(manifest.EngineKind));
    }

    [Fact]
    public void Copisteria_engine_kind_serializes_and_round_trips()
    {
        var manifest = ScoreJson.Read<AgentTaskManifest>(LegacyManifestJson) with { EngineKind = "Copisteria" };
        var json = ScoreJson.Write(manifest);
        Assert.Contains("\"engineKind\":\"Copisteria\"", json);
        Assert.Equal("Copisteria", ScoreJson.Read<AgentTaskManifest>(json).EngineKind);
        Assert.Equal(RecognitionEngineKind.Copisteria, AgentEngineKinds.Parse("copisteria"));
    }

    [Theory]
    [InlineData(null, RecognitionEngineKind.Audiveris)]
    [InlineData("", RecognitionEngineKind.Audiveris)]
    [InlineData("Audiveris", RecognitionEngineKind.Audiveris)]
    [InlineData("audiveris", RecognitionEngineKind.Audiveris)]
    [InlineData("Copisteria", RecognitionEngineKind.Copisteria)]
    [InlineData("copisteria", RecognitionEngineKind.Copisteria)]
    public void Known_and_missing_manifest_engines_parse(string? value, RecognitionEngineKind expected) =>
        Assert.Equal(expected, AgentEngineKinds.Parse(value));

    [Theory]
    [InlineData("Finale")]
    [InlineData("999")]
    public void Unsupported_manifest_engine_is_rejected(string value)
    {
        var error = Assert.Throws<ToolFailure>(() => AgentEngineKinds.Parse(value));
        Assert.Equal("invalid-engine", error.Code);
    }
}
