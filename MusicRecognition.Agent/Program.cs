namespace MusicRecognition.Agent;

internal static class Program
{
    private static async Task<int> Main(string[] args)
    {
        AgentCliOptions options;
        try
        {
            options = AgentCliOptions.Parse(args);
        }
        catch (Exception e)
        {
            Console.Error.WriteLine(e.Message);
            AgentCliOptions.PrintUsage();
            return 2;
        }
        if (options.ShowHelp)
        {
            AgentCliOptions.PrintUsage();
            return 0;
        }

        using var shutdown = new CancellationTokenSource();
        Console.CancelKeyPress += (_, e) =>
        {
            e.Cancel = true;
            shutdown.Cancel();
        };
        try
        {
            await new AgentHost(options).RunAsync(shutdown.Token);
            return 0;
        }
        catch (OperationCanceledException)
        {
            Console.WriteLine("[agent] stopped");
            return 0;
        }
        catch (Exception e)
        {
            Console.Error.WriteLine("[agent] fatal: " + e);
            return 1;
        }
    }
}
