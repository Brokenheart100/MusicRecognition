using System.Diagnostics;
using System.Runtime.InteropServices;

namespace MusicRecognition.Infrastructure.Recognition;

// 外部工具进程树的资源采样：把根进程放进一个 Windows Job Object，
// 由内核累计整棵树的 CPU 时间并记录峰值提交内存。
// 为什么不用 Process.TotalProcessorTime：Python 根进程大部分时间在等 Java 子进程，
// 只读根进程会把 40 秒识谱记成 0 秒 CPU。
internal sealed class ToolProcessMetrics : IDisposable
{
    private const uint ProcessTerminate = 0x0001;
    private const uint ProcessSetQuota = 0x0100;
    private const uint ProcessQueryInformation = 0x0400;
    private const int JobObjectBasicAndIoAccountingInformation = 8;
    private const int JobObjectExtendedLimitInformation = 9;
    private const double FileTimeTicksPerSecond = 10_000_000d;

    private readonly int _processId;
    private IntPtr _job;
    private ToolProcessMetricsSample _last;

    private ToolProcessMetrics(int processId, IntPtr job)
    {
        _processId = processId;
        _job = job;
    }

    // 返回 null 只表示当前平台不支持；Windows 上即使 Job 分配失败也会退回根进程采样。
    public static ToolProcessMetrics? TryAttach(int processId)
    {
        if (!OperatingSystem.IsWindows()) return null;

        var job = CreateJobObject(IntPtr.Zero, null);
        if (job == IntPtr.Zero) return new ToolProcessMetrics(processId, IntPtr.Zero);

        var process = OpenProcess(ProcessSetQuota | ProcessTerminate | ProcessQueryInformation, false, processId);
        if (process == IntPtr.Zero)
        {
            CloseHandle(job);
            return new ToolProcessMetrics(processId, IntPtr.Zero);
        }

        try
        {
            // 子进程会继承 Job；Python 在导入脚本后才启动 Java，因此通常能覆盖整棵树。
            if (!AssignProcessToJobObject(job, process))
            {
                CloseHandle(job);
                return new ToolProcessMetrics(processId, IntPtr.Zero);
            }

            return new ToolProcessMetrics(processId, job);
        }
        finally
        {
            CloseHandle(process);
        }
    }

    // 读取累计 CPU 与峰值内存；每次调用都保留历史最大值，进程退出后 Job 账本仍可读。
    public ToolProcessMetricsSample Sample()
    {
        if (_job == IntPtr.Zero) return SampleRootProcess();

        try
        {
            if (!TryQuery(JobObjectBasicAndIoAccountingInformation, out JobObjectBasicAndIoAccounting accounting))
                return _last;

            var cpuSeconds = (accounting.BasicInfo.TotalUserTime + accounting.BasicInfo.TotalKernelTime) / FileTimeTicksPerSecond;
            long peakBytes = 0;
            if (TryQuery(JobObjectExtendedLimitInformation, out JobObjectExtendedLimit limits))
                peakBytes = (long)limits.PeakJobMemoryUsed.ToUInt64();

            _last = new ToolProcessMetricsSample(
                Math.Max(_last.CpuSeconds, cpuSeconds),
                Math.Max(_last.PeakMemoryBytes, peakBytes));
            return _last;
        }
        catch (Exception e) when (e is InvalidOperationException or System.ComponentModel.Win32Exception or OverflowException)
        {
            return _last;
        }
    }

    private ToolProcessMetricsSample SampleRootProcess()
    {
        try
        {
            using var process = Process.GetProcessById(_processId);
            _last = new ToolProcessMetricsSample(
                Math.Max(_last.CpuSeconds, process.TotalProcessorTime.TotalSeconds),
                Math.Max(_last.PeakMemoryBytes, process.WorkingSet64));
        }
        catch (Exception e) when (e is ArgumentException or InvalidOperationException or System.ComponentModel.Win32Exception)
        {
            // 进程已退出或权限不足；返回上一次采样值。
        }

        return _last;
    }

    private bool TryQuery<T>(int informationClass, out T value) where T : struct
    {
        var size = Marshal.SizeOf<T>();
        var buffer = Marshal.AllocHGlobal(size);
        try
        {
            if (!QueryInformationJobObject(_job, informationClass, buffer, size, out _))
            {
                value = default;
                return false;
            }

            value = Marshal.PtrToStructure<T>(buffer);
            return true;
        }
        finally
        {
            Marshal.FreeHGlobal(buffer);
        }
    }

    public void Dispose()
    {
        if (_job == IntPtr.Zero) return;
        CloseHandle(_job);
        _job = IntPtr.Zero;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern IntPtr CreateJobObject(IntPtr lpJobAttributes, string? lpName);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AssignProcessToJobObject(IntPtr hJob, IntPtr hProcess);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr OpenProcess(uint dwDesiredAccess, bool bInheritHandle, int dwProcessId);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool QueryInformationJobObject(
        IntPtr hJob, int jobObjectInformationClass, IntPtr lpJobObjectInformation, int cbJobObjectInformationLength, out int lpReturnLength);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CloseHandle(IntPtr hObject);

    [StructLayout(LayoutKind.Sequential)]
    private struct JobObjectBasicAccounting
    {
        public long TotalUserTime;
        public long TotalKernelTime;
        public long ThisPeriodTotalUserTime;
        public long ThisPeriodTotalKernelTime;
        public uint TotalPageFaultCount;
        public uint TotalProcesses;
        public uint ActiveProcesses;
        public uint TotalTerminatedProcesses;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct IoCounters
    {
        public ulong ReadOperationCount;
        public ulong WriteOperationCount;
        public ulong OtherOperationCount;
        public ulong ReadTransferCount;
        public ulong WriteTransferCount;
        public ulong OtherTransferCount;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct JobObjectBasicAndIoAccounting
    {
        public JobObjectBasicAccounting BasicInfo;
        public IoCounters IoInfo;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct JobObjectBasicLimit
    {
        public long PerProcessUserTimeLimit;
        public long PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize;
        public UIntPtr MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass;
        public uint SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct JobObjectExtendedLimit
    {
        public JobObjectBasicLimit BasicLimitInformation;
        public IoCounters IoInfo;
        public UIntPtr ProcessMemoryLimit;
        public UIntPtr JobMemoryLimit;
        public UIntPtr PeakProcessMemoryUsed;
        public UIntPtr PeakJobMemoryUsed;
    }
}

internal readonly record struct ToolProcessMetricsSample(double CpuSeconds, long PeakMemoryBytes);
