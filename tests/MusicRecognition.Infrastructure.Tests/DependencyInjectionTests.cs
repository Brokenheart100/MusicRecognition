using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Diagnostics.HealthChecks;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Options;
using MusicRecognition.Application.Handlers;
using MusicRecognition.Application.Interfaces;
using MusicRecognition.Infrastructure;
using MusicRecognition.Infrastructure.Caching;
using Xunit;

public sealed class DependencyInjectionTests
{
    [Fact]
    public void Redis_connection_registers_Redis_cache_and_health_check()
    {
        using var host = BuildHost("127.0.0.1:6379,password=test");

        Assert.IsType<RedisRevisionCache>(host.Services.GetRequiredService<IRevisionCache>());
        using var scope = host.Services.CreateScope();
        Assert.IsType<ScoreService>(scope.ServiceProvider.GetRequiredService<IScoreService>());
        Assert.Single(HealthCheckNames(host), name => name == "redis-cache");
    }

    [Fact]
    public void Missing_redis_connection_registers_null_cache_without_redis_health_check()
    {
        using var host = BuildHost(redisConnection: null);

        Assert.IsType<NullRevisionCache>(host.Services.GetRequiredService<IRevisionCache>());
        Assert.DoesNotContain("redis-cache", HealthCheckNames(host));
    }

    [Fact]
    public void Invalid_revision_cache_options_are_rejected_during_registration()
    {
        var builder = Host.CreateApplicationBuilder();
        builder.Configuration.AddInMemoryCollection(Configuration("127.0.0.1:6379", new Dictionary<string, string?>
        {
            ["RevisionCache:FailureBackoffSeconds"] = "301"
        }));

        var error = Assert.Throws<InvalidOperationException>(() => builder.AddRecognition(worker: false));
        Assert.Contains("RevisionCache:FailureBackoffSeconds", error.Message);
    }

    private static IHost BuildHost(string? redisConnection)
    {
        var builder = Host.CreateApplicationBuilder();
        builder.Configuration.AddInMemoryCollection(Configuration(redisConnection));
        builder.AddRecognition(worker: false);
        return builder.Build();
    }

    private static Dictionary<string, string?> Configuration(string? redisConnection, Dictionary<string, string?>? extra = null)
    {
        var values = new Dictionary<string, string?>
        {
            ["Recognition:RepositoryRoot"] = AppContext.BaseDirectory,
            ["Recognition:DataRoot"] = Path.Combine(Path.GetTempPath(), "musicrecognition-di-tests"),
            ["ConnectionStrings:recognitiondb"] = "Host=127.0.0.1;Port=1;Database=unused;Username=unused;Password=unused",
            ["ConnectionStrings:redis"] = redisConnection ?? ""
        };
        if (extra is not null) foreach (var (key, value) in extra) values[key] = value;
        return values;
    }

    private static string[] HealthCheckNames(IHost host) =>
        host.Services.GetRequiredService<IOptions<HealthCheckServiceOptions>>().Value.Registrations.Select(r => r.Name).ToArray();
}
