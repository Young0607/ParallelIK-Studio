// ParallelIK Studio · 桌面端一体化软件（Windows x64，单文件 exe）
// 双通道（v2.3.0 起）：
//   · 内测版 Beta   — 源码来自开发工作区 D:\ParallelIK，端口 127.0.0.1:8761，exe ParallelIK-Studio-Beta.exe，
//                     配置/日志在 %APPDATA%\ParallelIK\Beta\ComputeRunner，版本库 %LOCALAPPDATA%\ParallelIK\Beta\versions；
//   · 发布版 Stable — 从内测版测试通过后由 scripts\promote.ps1 同步到冻结运行区 ParallelIKStudio-Release，端口 127.0.0.1:8760，
//                     exe ParallelIK-Studio.exe，配置/日志在 %APPDATA%\ParallelIK\ComputeRunner，版本库 %LOCALAPPDATA%\ParallelIK\versions。
// 两通道可同时运行（端口/单实例互斥体/应用窗口 Profile/配置/版本库全部隔离）。
// 编译（.NET Framework 4.x 自带 csc.exe，C# 5 语法；构建脚本会替换下方 Channel / Version 两行常量）：
//   内测版：pwsh -File scripts\beta.ps1；发布同步：pwsh -File scripts\promote.ps1；兼容旧入口 scripts\release.ps1
//
// v2.2.0 起只保留「本地运行的桌面软件模式」：
//   1. 本机计算服务守护：python 后端只监听 127.0.0.1:8760，离线自动重启（两段式健康探测防误判，单实例独占端口）；
//   2. 桌面工作台：用 Edge/Chrome 的 --app 独立窗口直连 http://127.0.0.1:8760/（无地址栏/标签页，独立 Profile）；
//   3. 已删除网页模式：公网隧道（tunnelmole/keepalive）、公网分享开关、8762 桥接与配对服务、公网页面地址与
//      普通浏览器打开入口、浏览器扩展均不再存在；
//   4. 本地软件管理与稳定更新：本地发布目录 releases\（或 config.txt 的 feedUrl）→ 检查更新 →
//      强制 SHA-256/大小校验 → 版本库内临时目录原子安装到 %LOCALAPPDATA%\ParallelIK\versions\vX.Y.Z\ →
//      等待旧进程完全退出后再启动新版本（可回滚任意已安装版本）；
//   5. 单实例：再次启动唤醒已运行实例并打开桌面工作台；关闭主面板最小化到托盘；
//      启动参数 --minimized（仅托盘）/ --open（启动后直接弹出工作台窗口）。
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

namespace ParallelIKStudioApp
{
    // ======================================================================
    // 文件日志（发布版 %APPDATA%\ParallelIK\ComputeRunner\studio.log，内测版 %APPDATA%\ParallelIK\Beta\ComputeRunner\studio.log；超过 2 MB 轮转为 .log.1）
    // ======================================================================
    static class StudioLog
    {
        static readonly object _lk = new object();
        public static void Write(string msg)
        {
            try
            {
                lock (_lk)
                {
                    string dir = AppConfig.LogDir;
                    Directory.CreateDirectory(dir);
                    string fp = Path.Combine(dir, "studio.log");
                    try
                    {
                        FileInfo fi = new FileInfo(fp);
                        if (fi.Exists && fi.Length > 2 * 1024 * 1024)
                        {
                            string bak = fp + ".1";
                            if (File.Exists(bak)) File.Delete(bak);
                            File.Move(fp, bak);
                        }
                    }
                    catch (Exception) { }
                    string line = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss.fff", CultureInfo.InvariantCulture) + "  " + msg + "\r\n";
                    File.AppendAllText(fp, line, new UTF8Encoding(false));
                }
            }
            catch (Exception) { }
        }
    }

    // ======================================================================
    // 配置（发布版 %APPDATA%\ParallelIK\ComputeRunner\config.txt；内测版 %APPDATA%\ParallelIK\Beta\ComputeRunner\config.txt，key=value）
    //   v2.2.0 起只保留本地相关键：studioDir / releaseDir / feedUrl / versionsDir；
    //   旧版的 webUrl / publicShare / port 键在读取时直接忽略，保存时不再写回。
    // ======================================================================
    static class AppConfig
    {
        // ---- 双通道身份（构建脚本会替换 Channel / Version 两行）----
        public const string Channel = "beta";
        public const string Version = "2.3.0-beta.1";
        public const string ChannelLabel = Channel == "beta" ? "内测版" : "发布版";
        public const string ExeName = Channel == "beta" ? "ParallelIK-Studio-Beta.exe" : "ParallelIK-Studio.exe";
        public const int Port = Channel == "beta" ? 8761 : 8760;
        public static bool IsBeta { get { return Channel == "beta"; } }
        public static string LocalWebUrl { get { return "http://127.0.0.1:" + Port.ToString(CultureInfo.InvariantCulture) + "/"; } }
        public static string StudioDir = "";
        // ---- 本地软件管理（版本与更新）----
        public static string ReleaseDir = "";    // 本地发布目录（含 manifest.json / latest.json；留空 = 自动探测 <工程目录>\releases[-beta]）
        public static string FeedUrl = "";       // 公网静态更新源（可选；留空 = 只用本地发布目录）
        public static string VersionsDir = "";   // 本地版本库目录（留空 = 发布版 %LOCALAPPDATA%\ParallelIK\versions；内测版 %LOCALAPPDATA%\ParallelIK\Beta\versions）

        public static string AppDataRoot
        {
            get
            {
                string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "ParallelIK");
                if (IsBeta) root = Path.Combine(root, "Beta");
                return root;
            }
        }
        public static string LocalRoot
        {
            get
            {
                string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ParallelIK");
                if (IsBeta) root = Path.Combine(root, "Beta");
                return root;
            }
        }
        public static string WindowProfileDir { get { return Path.Combine(LocalRoot, "StudioAppWindow"); } }
        static string DirPath { get { return Path.Combine(AppDataRoot, "ComputeRunner"); } }
        public static string LogDir { get { return DirPath; } }
        public static string FilePath { get { return Path.Combine(DirPath, "config.txt"); } }

        public static void Load()
        {
            try
            {
                if (!File.Exists(FilePath)) return;
                foreach (string raw in File.ReadAllLines(FilePath, Encoding.UTF8))
                {
                    string line = raw.Trim();
                    if (line.Length == 0 || line.StartsWith("#")) continue;
                    int eq = line.IndexOf('=');
                    if (eq <= 0) continue;
                    string k = line.Substring(0, eq).Trim();
                    string v = line.Substring(eq + 1).Trim();
                    if (k == "studioDir" && v.Length > 0) StudioDir = v;
                    else if (k == "releaseDir") ReleaseDir = v;
                    else if (k == "feedUrl") FeedUrl = v;
                    else if (k == "versionsDir") VersionsDir = v;
                }
            }
            catch (Exception) { /* 配置损坏时用默认值 */ }
        }
        public static void Save()
        {
            try
            {
                Directory.CreateDirectory(DirPath);
                StringBuilder sb = new StringBuilder();
                sb.AppendLine("# ParallelIK Studio 桌面端配置（v" + Version + " · " + ChannelLabel + " · 本地桌面软件模式）");
                sb.AppendLine("studioDir=" + StudioDir);
                if (!string.IsNullOrEmpty(ReleaseDir)) sb.AppendLine("releaseDir=" + ReleaseDir);
                if (!string.IsNullOrEmpty(FeedUrl)) sb.AppendLine("feedUrl=" + FeedUrl);
                if (!string.IsNullOrEmpty(VersionsDir)) sb.AppendLine("versionsDir=" + VersionsDir);
                File.WriteAllText(FilePath, sb.ToString(), new UTF8Encoding(false));
            }
            catch (Exception) { /* ignore */ }
        }
    }

    // ======================================================================
    // 轻量 JSON 解析（JavaScriptSerializer，.NET Framework 自带）
    // ======================================================================
    static class JsonUtil
    {
        public static Dictionary<string, object> ParseObject(string s)
        {
            Dictionary<string, object> d = new Dictionary<string, object>();
            try
            {
                if (string.IsNullOrEmpty(s)) return d;
                JavaScriptSerializer js = new JavaScriptSerializer();
                js.MaxJsonLength = 64 * 1024 * 1024;
                Dictionary<string, object> r = js.Deserialize<Dictionary<string, object>>(s);
                if (r != null) return r;
            }
            catch (Exception) { }
            return d;
        }
        public static string GetStr(Dictionary<string, object> d, string k)
        {
            object v;
            if (d != null && d.TryGetValue(k, out v) && v != null) return Convert.ToString(v, CultureInfo.InvariantCulture);
            return "";
        }
        public static bool GetBool(Dictionary<string, object> d, string k, bool def)
        {
            object v;
            if (d != null && d.TryGetValue(k, out v) && v != null)
            {
                if (v is bool) return (bool)v;
                string s = Convert.ToString(v, CultureInfo.InvariantCulture).ToLowerInvariant();
                if (s == "true" || s == "1") return true;
                if (s == "false" || s == "0") return false;
            }
            return def;
        }
        public static string Format(double v, int digits)
        {
            if (double.IsNaN(v) || double.IsInfinity(v)) return "0";
            return Math.Round(v, digits).ToString(CultureInfo.InvariantCulture);
        }
    }

    // ======================================================================
    // 系统信息（CPU 型号 / 逻辑核数 / 内存）
    // ======================================================================
    static class SysInfo
    {
        [StructLayout(LayoutKind.Sequential)]
        struct MEMORYSTATUSEX
        {
            public uint dwLength; public uint dwMemoryLoad;
            public ulong ullTotalPhys; public ulong ullAvailPhys;
            public ulong ullTotalPageFile; public ulong ullAvailPageFile;
            public ulong ullTotalVirtual; public ulong ullAvailVirtual;
            public ulong ullAvailExtendedVirtual;
        }
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool GlobalMemoryStatusEx(ref MEMORYSTATUSEX lpBuffer);

        public static string CpuName()
        {
            try
            {
                using (RegistryKey k = Registry.LocalMachine.OpenSubKey(@"HARDWARE\DESCRIPTION\System\CentralProcessor\0"))
                {
                    if (k != null)
                    {
                        object v = k.GetValue("ProcessorNameString");
                        if (v != null) return v.ToString().Trim();
                    }
                }
            }
            catch (Exception) { }
            return "未知 CPU";
        }
        public static int Cores { get { return Environment.ProcessorCount; } }
        public static void MemoryGb(out double totalGb, out double availGb)
        {
            totalGb = 0; availGb = 0;
            try
            {
                MEMORYSTATUSEX m = new MEMORYSTATUSEX();
                m.dwLength = (uint)Marshal.SizeOf(typeof(MEMORYSTATUSEX));
                if (GlobalMemoryStatusEx(ref m))
                {
                    totalGb = Math.Round(m.ullTotalPhys / 1073741824.0, 1);
                    availGb = Math.Round(m.ullAvailPhys / 1073741824.0, 1);
                }
            }
            catch (Exception) { }
        }
    }

    // ======================================================================
    // 本机计算服务（par_ik 后端；发布版 127.0.0.1:8760，内测版 127.0.0.1:8761）
    // ======================================================================
    static class Backend
    {
        public static string Url { get { return "http://127.0.0.1:" + AppConfig.Port.ToString(CultureInfo.InvariantCulture); } }
        public const string ExpectedName = "ParallelIK Studio";
        public static volatile bool Online = false;
        public static volatile string Version = "";
        public static volatile int Sessions = 0;
        public static volatile int LatencyMs = 0;
        public static volatile bool Starting = false;
        public static volatile bool Ensuring = false;   // EnsureRunning 进行中（含前置健康探测）——防止定时器自动重启重复触发/重复记日志
        public static string LastError = "";
        static Process _proc = null;
        static readonly object _lk = new object();
        public static bool Owned { get { lock (_lk) { return _proc != null; } } }

        public static string FindStudioDir()
        {
            List<string> cand = new List<string>();
            if (!string.IsNullOrEmpty(AppConfig.StudioDir)) cand.Add(AppConfig.StudioDir);
            try
            {
                string exeDir = Path.GetDirectoryName(Application.ExecutablePath);
                string d = exeDir;
                for (int i = 0; i < 4 && !string.IsNullOrEmpty(d); i++)
                {
                    cand.Add(d);
                    cand.Add(Path.Combine(d, "ParallelIKStudio"));
                    d = Path.GetDirectoryName(d);
                }
            }
            catch (Exception) { }
            cand.Add(@"D:\ParallelIK");
            cand.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ParallelIKStudio"));
            cand.Add(@"C:\ParallelIKStudio");
            foreach (string c in cand)
            {
                try
                {
                    if (string.IsNullOrEmpty(c)) continue;
                    if (File.Exists(Path.Combine(c, @".venv\Scripts\python.exe")) && Directory.Exists(Path.Combine(c, "par_ik")))
                        return Path.GetFullPath(c);
                }
                catch (Exception) { }
            }
            return "";
        }

        static bool ProbeHealth(int timeoutMs, out int latencyMs)
        {
            latencyMs = 0;
            Stopwatch sw = Stopwatch.StartNew();
            try
            {
                HttpWebRequest req = (HttpWebRequest)WebRequest.Create(Url + "/api/health");
                req.Method = "GET";
                req.Timeout = timeoutMs;
                req.ReadWriteTimeout = timeoutMs;
                req.Proxy = null;
                req.KeepAlive = false;
                using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                using (StreamReader sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                {
                    string txt = sr.ReadToEnd();
                    Dictionary<string, object> d = JsonUtil.ParseObject(txt);
                    object okv, namev;
                    bool ok = d.TryGetValue("ok", out okv) && okv is bool && (bool)okv;
                    string name = d.TryGetValue("name", out namev) && namev != null ? Convert.ToString(namev) : "";
                    if (ok && name == ExpectedName)
                    {
                        object vv; Version = d.TryGetValue("version", out vv) && vv != null ? Convert.ToString(vv) : "";
                        int sv = 0;
                        object svv; if (d.TryGetValue("sessions", out svv) && svv != null) int.TryParse(Convert.ToString(svv, CultureInfo.InvariantCulture), out sv);
                        Sessions = sv;
                        latencyMs = (int)sw.ElapsedMilliseconds;
                        LastError = "";
                        return true;
                    }
                    LastError = AppConfig.Port + " 端口上的服务不是 ParallelIK 后端";
                }
            }
            catch (Exception ex)
            {
                LastError = ex.Message;
            }
            return false;
        }

        public static bool CheckHealth()
        {
            // 两段式探测（v2.1.1）：重计算期间 /api/health 可能被推迟 2–10 s；先 1.5 s 快探，
            // 失败后再 15 s 长超时复探一次，两次都失败才判定离线（真正宕机时连接被拒是即时的）。
            int ms;
            if (ProbeHealth(1500, out ms)) { LatencyMs = ms; Online = true; return true; }
            if (ProbeHealth(15000, out ms)) { LatencyMs = ms; Online = true; return true; }
            Online = false;
            return false;
        }

        // 启动/守护路径专用：只做一次 1.5 s 快探（不跑 15 s 复探）。
        // 死端口上 HttpWebRequest 的首次探测会吃满 1500 ms 超时才收到拒绝（之后才变成立即拒绝），
        // 若这里也跑两段式，EnsureRunning + EnsureRunningCore 各探测一次会白等 ~7 s 才能拉起后端；
        // 快探失败后进入 PortListening 判定：端口真的有人监听 → 等待其恢复；没人监听 → 立即启动。
        public static bool CheckHealthFast()
        {
            int ms;
            if (ProbeHealth(1500, out ms)) { LatencyMs = ms; Online = true; return true; }
            Online = false;
            return false;
        }

        static bool PortListening(int port)
        {
            try
            {
                using (System.Net.Sockets.TcpClient c = new System.Net.Sockets.TcpClient())
                {
                    IAsyncResult ar = c.BeginConnect(IPAddress.Loopback, port, null, null);
                    if (!ar.AsyncWaitHandle.WaitOne(500)) return false;
                    c.EndConnect(ar);
                    return true;
                }
            }
            catch (Exception) { return false; }
        }

        static int _ensuring = 0;
        public static bool EnsureRunning(Action<string> log)
        {
            Ensuring = true;
            try
            {
                if (CheckHealthFast()) { log("已检测到运行中的本机计算服务（127.0.0.1:" + AppConfig.Port + "），直接复用"); return true; }
                // 并发保护：已有线程在启动中时等待其完成（最多 ~21 s），避免同时拉起两个后端进程
                if (Interlocked.CompareExchange(ref _ensuring, 1, 0) != 0)
                {
                    for (int i = 0; i < 70; i++)
                    {
                        Thread.Sleep(300);
                        if (CheckHealthFast()) return true;
                    }
                    return CheckHealthFast();
                }
                try { return EnsureRunningCore(log); }
                finally { Interlocked.Exchange(ref _ensuring, 0); }
            }
            finally { Ensuring = false; }
        }
        static bool EnsureRunningCore(Action<string> log)
        {
            // 调用方 EnsureRunning 已做过一次 CheckHealthFast 快探（失败才进入这里），不再重复探测省 1.5 s；
            // 若恰好有别的进程刚把后端拉起来，下面的 PortListening 分支会等待并复用它。
            // 端口仍被监听（旧后端只是忙 / 正在退出）：绝不盲目再起一个 python
            if (PortListening(AppConfig.Port))
            {
                log("端口 " + AppConfig.Port + " 已有进程监听（可能正在执行重计算），等待其恢复响应，不重复启动后端…");
                Starting = true;
                try
                {
                    for (int i = 0; i < 20; i++)
                    {
                        Thread.Sleep(300);
                        int msFast;
                        if (ProbeHealth(1500, out msFast))
                        {
                            LatencyMs = msFast;
                            Online = true;
                            log("已检测到运行中的本机计算服务（127.0.0.1:" + AppConfig.Port + "），直接复用");
                            return true;
                        }
                    }
                }
                finally { Starting = false; }
                LastError = AppConfig.Port + " 端口被占用但未响应 /api/health";
                log("等待 " + AppConfig.Port + " 端口恢复响应超时（未重复启动后端，稍后自动重试）");
                return false;
            }
            string dir = FindStudioDir();
            if (dir.Length == 0)
            {
                log("未找到 ParallelIKStudio 目录（需要含 .venv\\Scripts\\python.exe 与 par_ik\\）—— 请在主面板里点「更改目录…」选择");
                LastError = "未找到 ParallelIKStudio 目录";
                return false;
            }
            if (string.IsNullOrEmpty(AppConfig.StudioDir)) { AppConfig.StudioDir = dir; AppConfig.Save(); }
            string py = Path.Combine(dir, @".venv\Scripts\python.exe");
            lock (_lk)
            {
                try
                {
                    if (_proc != null && !_proc.HasExited) return true;
                }
                catch (Exception) { _proc = null; }
                try
                {
                    // 用不继承句柄的方式启动后端
                    _proc = ProcUtil.StartHidden(py, "-m par_ik.cli serve --host 127.0.0.1 --port " + AppConfig.Port.ToString(CultureInfo.InvariantCulture) + " --no-browser --quiet", dir);
                }
                catch (Exception ex)
                {
                    log("启动本机计算服务失败：" + ex.Message);
                    LastError = ex.Message;
                    return false;
                }
            }
            Starting = true;
            log("正在启动本机计算服务：.venv\\Scripts\\python.exe -m par_ik.cli serve --host 127.0.0.1 --port " + AppConfig.Port + "（" + AppConfig.ChannelLabel + " · 目录 " + dir + "）");
            for (int i = 0; i < 70; i++)
            {
                Thread.Sleep(300);
                if (CheckHealth()) { Starting = false; log("本机计算服务已就绪（" + LatencyMs + " ms）· 版本 " + Version); return true; }
            }
            Starting = false;
            log("本机计算服务启动超时，请检查 " + dir + " 的 Python 环境与依赖");
            return false;
        }

        public static void StopIfOwned()
        {
            lock (_lk)
            {
                if (_proc != null)
                {
                    try
                    {
                        int pid = _proc.Id;
                        bool exited = false;
                        try { exited = _proc.HasExited; } catch (Exception) { exited = true; }
                        if (!exited) ProcUtil.KillTree(pid);   // Windows venv 的 python.exe 是启动器：必须连同子进程（真正的解释器）一起结束，否则后端会残留
                    }
                    catch (Exception) { }
                }
                _proc = null;
            }
        }
    }

    // ======================================================================
    // 进程与窗口工具
    // ======================================================================
    static class ProcUtil
    {
        // ---- 原生 CreateProcess：bInheritHandles = FALSE ----
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        struct STARTUPINFO
        {
            public int cb; public string lpReserved; public string lpDesktop; public string lpTitle;
            public int dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
            public short wShowWindow, cbReserved2; public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct PROCESS_INFORMATION { public IntPtr hProcess, hThread; public int dwProcessId, dwThreadId; }
        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        static extern bool CreateProcess(string lpApplicationName, StringBuilder lpCommandLine,
            IntPtr lpProcessAttributes, IntPtr lpThreadAttributes, bool bInheritHandles, uint dwCreationFlags,
            IntPtr lpEnvironment, string lpCurrentDirectory, ref STARTUPINFO lpStartupInfo, out PROCESS_INFORMATION lpProcessInformation);
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool CloseHandle(IntPtr hObject);
        const uint CREATE_NO_WINDOW = 0x08000000;

        public static Process StartHidden(string exe, string args, string workDir)
        {
            STARTUPINFO si = new STARTUPINFO();
            si.cb = Marshal.SizeOf(typeof(STARTUPINFO));
            PROCESS_INFORMATION pi;
            StringBuilder cmd = new StringBuilder("\"" + exe + "\"" + (string.IsNullOrEmpty(args) ? "" : " " + args));
            bool ok = CreateProcess(null, cmd, IntPtr.Zero, IntPtr.Zero, false, CREATE_NO_WINDOW, IntPtr.Zero,
                string.IsNullOrEmpty(workDir) ? null : workDir, ref si, out pi);
            if (!ok) throw new Exception("CreateProcess 失败（Win32 错误 " + Marshal.GetLastWin32Error().ToString(CultureInfo.InvariantCulture) + "）：" + exe);
            CloseHandle(pi.hThread); CloseHandle(pi.hProcess);
            return Process.GetProcessById(pi.dwProcessId);
        }

        delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
        [DllImport("user32.dll")] static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lParam);
        [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
        [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
        [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
        [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder sb, int max);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder sb, int max);

        // 应用窗口的专属 Profile 被强杀后 exit_type=Crashed，启动前改回 Normal 避免 Edge 弹“恢复页面”
        public static void SanitizeAppProfile(string profile)
        {
            try
            {
                string pref = Path.Combine(Path.Combine(profile, "Default"), "Preferences");
                if (!File.Exists(pref)) return;
                string txt = File.ReadAllText(pref, Encoding.UTF8);
                JavaScriptSerializer ser = new JavaScriptSerializer();
                ser.MaxJsonLength = int.MaxValue;
                Dictionary<string, object> root = ser.DeserializeObject(txt) as Dictionary<string, object>;
                if (root == null) return;
                Dictionary<string, object> prof = null;
                object po;
                if (root.TryGetValue("profile", out po)) prof = po as Dictionary<string, object>;
                if (prof == null) { prof = new Dictionary<string, object>(); root["profile"] = prof; }
                bool changed = false;
                object et;
                if (!prof.TryGetValue("exit_type", out et) || !(et is string) || ((string)et) != "Normal") { prof["exit_type"] = "Normal"; changed = true; }
                object ec;
                if (!prof.TryGetValue("exited_cleanly", out ec) || !(ec is bool) || !((bool)ec)) { prof["exited_cleanly"] = true; changed = true; }
                if (changed) File.WriteAllText(pref, ser.Serialize(root), new UTF8Encoding(false));
            }
            catch (Exception) { }
        }

        // 等待应用窗口出现：若最小化则还原，并尝试置前（标题含「并联机构设计映射计算平台」且不含浏览器名后缀）
        public static bool EnsureAppWindowFront(int maxWaitMs)
        {
            DateTime t0 = DateTime.UtcNow;
            while ((DateTime.UtcNow - t0).TotalMilliseconds < maxWaitMs)
            {
                IntPtr found = IntPtr.Zero;
                EnumWindows(delegate(IntPtr h, IntPtr lp)
                {
                    try
                    {
                        if (!IsWindowVisible(h)) return true;
                        StringBuilder cls = new StringBuilder(64);
                        GetClassName(h, cls, cls.Capacity);
                        if (cls.ToString() != "Chrome_WidgetWin_1") return true;
                        StringBuilder sb = new StringBuilder(256);
                        GetWindowText(h, sb, sb.Capacity);
                        string t = sb.ToString();
                        if (t.IndexOf("并联机构设计映射计算平台", StringComparison.Ordinal) < 0) return true;
                        // 双通道隔离：内测版工作台标题带「内测版」，发布版不带；只置前本通道窗口
                        bool titleBeta = t.IndexOf("内测版", StringComparison.Ordinal) >= 0;
                        if (AppConfig.IsBeta != titleBeta) return true;
                        if (t.IndexOf("Microsoft", StringComparison.OrdinalIgnoreCase) >= 0 || t.IndexOf("Edge", StringComparison.OrdinalIgnoreCase) >= 0 || t.IndexOf("Chrome", StringComparison.OrdinalIgnoreCase) >= 0) return true;
                        found = h;
                        return false;
                    }
                    catch (Exception) { return true; }
                }, IntPtr.Zero);
                if (found != IntPtr.Zero)
                {
                    if (IsIconic(found)) ShowWindow(found, 9); // SW_RESTORE
                    SetForegroundWindow(found);
                    return true;
                }
                Thread.Sleep(250);
            }
            return false;
        }

        public static void KillTree(int pid)
        {
            try
            {
                Process kp = StartHidden("taskkill.exe", "/F /T /PID " + pid.ToString(CultureInfo.InvariantCulture), null);
                if (kp != null) { try { kp.WaitForExit(4000); } catch (Exception) { } }
            }
            catch (Exception) { }
        }

        // 启动时清理上一次异常退出遗留的孤儿：
        //   - 旧 Studio 的应用窗口（msedge --app ... --user-data-dir=...\ StudioAppWindow 或 ...\Beta\StudioAppWindow）
        //   - 旧版（<=v2.2.0 之前）遗留的隧道保活 node 进程（keepalive.mjs / tunnelmole）与 v1 运行器进程
        //   v2.3.0 双通道隔离：只清理本通道 Profile 的应用窗口，避免内测版启动时误杀发布版工作台，反之亦然。
        public static void KillOrphans()
        {
            DateTime t0 = DateTime.UtcNow;
            try
            {
                string profilePat = AppConfig.IsBeta ? @"*\ParallelIK\Beta\StudioAppWindow*" : @"*\ParallelIK\StudioAppWindow*";
                string script = "Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and ( ($_.CommandLine -and ($_.CommandLine -like '" + profilePat + "' -or $_.CommandLine -like '*keepalive.mjs*' -or $_.CommandLine -like '*tunnelmole*')) -or $_.Name -eq 'ParallelIK-ComputeRunner.exe' ) } | ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } catch {} }";
                string enc = Convert.ToBase64String(Encoding.Unicode.GetBytes(script));
                Process p = StartHidden("powershell.exe", "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -EncodedCommand " + enc, null);
                bool exited = false;
                if (p != null) { try { exited = p.WaitForExit(10000); } catch (Exception) { } }
                StudioLog.Write("[KillOrphans] exited=" + exited + " took_ms=" + (int)(DateTime.UtcNow - t0).TotalMilliseconds);
            }
            catch (Exception ex) { StudioLog.Write("[KillOrphans] err=" + ex.Message); }
        }
    }

    // ======================================================================
    // 本地软件管理（版本与更新 · 双周发布生态）
    //   发布源：本地发布目录（<工程目录>\releases，含 manifest.json / latest.json + v<ver>\*.zip + sha256.txt）
    //           或可选远端静态更新源（config.txt 的 feedUrl 指向 latest.json / manifest.json）
    //   版本库：%LOCALAPPDATA%\ParallelIK\versions\v<ver>\ParallelIK-Studio.exe（可切换 / 回滚任意已安装版本）
    //   安全（v2.2.0 加固）：安装包大小 + SHA-256 必须全部校验通过才进入版本库；解压与组装在版本库同卷临时目录
    //           完成 → 目录改名原子落位（失败自动回滚旧目录），不再出现半安装的 v<ver> 目录；
    //           切换重启时后台启动器等待旧进程完全退出后再拉起新 exe（避免单实例互斥抢占导致升级后无进程）。
    // ======================================================================
    static class ReleaseManager
    {
        public class ReleaseInfo
        {
            public string Version = "";
            public string Date = "";
            public string Title = "";
            public string Notes = "";
            public string File = "";
            public string Url = "";
            public long Size = 0;
            public string Sha256 = "";
        }
        public class CheckResult
        {
            public bool Ok = false;
            public bool IsRemote = false;
            public string Error = "";
            public string Source = "";
            public string RelDir = "";
            public string Current = "";
            public string Latest = "";
            public string ReleaseDate = "";
            public string Title = "";
            public string Notes = "";
            public string File = "";
            public string Url = "";
            public long Size = 0;
            public string Sha256 = "";
            public int CadenceDays = 14;
            public string NextReleaseDate = "";
            public string UpdatedAt = "";
            public List<ReleaseInfo> Releases = new List<ReleaseInfo>();
            public bool HasUpdate { get { return Ok && Latest.Length > 0 && Current.Length > 0 && CompareVersions(Latest, Current) > 0; } }
        }

        // ---------------- 路径 ----------------
        public static string VersionsDir
        {
            get
            {
                try
                {
                    if (!string.IsNullOrEmpty(AppConfig.VersionsDir) && AppConfig.VersionsDir.Trim().Length > 0) return Path.GetFullPath(AppConfig.VersionsDir.Trim());
                }
                catch (Exception) { }
                return Path.Combine(AppConfig.LocalRoot, "versions");
            }
        }
        public static string ReleaseDir
        {
            get
            {
                try { if (!string.IsNullOrEmpty(AppConfig.ReleaseDir) && AppConfig.ReleaseDir.Trim().Length > 0) return Path.GetFullPath(AppConfig.ReleaseDir.Trim()); } catch (Exception) { }
                string feedFolder = AppConfig.IsBeta ? "releases-beta" : "releases";
                List<string> cand = new List<string>();
                try
                {
                    string sd = Backend.FindStudioDir();
                    if (sd.Length > 0) cand.Add(Path.Combine(sd, feedFolder));
                }
                catch (Exception) { }
                try
                {
                    string exeDir = Path.GetDirectoryName(Application.ExecutablePath);
                    string d = exeDir;
                    for (int i = 0; i < 4 && !string.IsNullOrEmpty(d); i++)
                    {
                        cand.Add(Path.Combine(d, feedFolder));
                        d = Path.GetDirectoryName(d);
                    }
                }
                catch (Exception) { }
                try { cand.Add(Path.Combine(AppConfig.LocalRoot, feedFolder)); } catch (Exception) { }
                foreach (string c in cand)
                {
                    try
                    {
                        if (string.IsNullOrEmpty(c)) continue;
                        if (File.Exists(Path.Combine(c, "manifest.json")) || File.Exists(Path.Combine(c, "latest.json"))) return Path.GetFullPath(c);
                    }
                    catch (Exception) { }
                }
                return cand.Count > 0 ? cand[0] : "";
            }
        }
        public static string InstalledDir(string ver)
        {
            return Path.Combine(VersionsDir, "v" + NormalizeVer(ver));
        }
        public static string InstalledExePath(string ver)
        {
            return Path.Combine(InstalledDir(ver), AppConfig.ExeName);
        }
        public static bool IsInstalled(string ver)
        {
            try
            {
                string v = NormalizeVer(ver);
                if (v.Length == 0) return false;
                string dir = InstalledDir(v);
                string exe = Path.Combine(dir, AppConfig.ExeName);
                if (!File.Exists(exe)) return false;
                FileInfo fi = new FileInfo(exe);
                if (fi.Length <= 0) return false;
                // 若有 installed.json 且记录了 sha256：必须与当前 exe 一致才视为已安装（拒绝半安装/损坏目录）
                string meta = Path.Combine(dir, "installed.json");
                if (File.Exists(meta))
                {
                    try
                    {
                        string mtxt = File.ReadAllText(meta, Encoding.UTF8);
                        int i = mtxt.IndexOf("\"sha256\"");
                        if (i >= 0)
                        {
                            int c = mtxt.IndexOf(':', i);
                            int q1 = c >= 0 ? mtxt.IndexOf('"', c + 1) : -1;
                            int q2 = q1 >= 0 ? mtxt.IndexOf('"', q1 + 1) : -1;
                            if (q1 > 0 && q2 > q1)
                            {
                                string want = mtxt.Substring(q1 + 1, q2 - q1 - 1).Trim();
                                if (want.Length == 64)
                                {
                                    string got = Sha256OfFile(exe);
                                    if (!string.Equals(got, want, StringComparison.OrdinalIgnoreCase)) return false;
                                }
                            }
                        }
                    }
                    catch (Exception) { }
                }
                return true;
            }
            catch (Exception) { return false; }
        }

        // ---------------- 语义化版本（v2.3.0 起支持 -beta.N 预发布标签：2.3.0-beta.2 < 2.3.0-beta.10 < 2.3.0） ----------------
        public static string NormalizeVer(string v)
        {
            if (string.IsNullOrEmpty(v)) return "";
            string s = v.Trim();
            if (s.Length > 0 && (s[0] == 'v' || s[0] == 'V')) s = s.Substring(1);
            return s.Trim();
        }
        static int[] ParseVer(string v)
        {
            int[] r = new int[] { 0, 0, 0 };
            string s = NormalizeVer(v);
            if (s.Length == 0) return r;
            int cut = s.IndexOfAny(new char[] { '-', '+', ' ' });
            if (cut >= 0) s = s.Substring(0, cut);
            string[] p = s.Split('.');
            for (int i = 0; i < 3 && i < p.Length; i++)
            {
                int n;
                if (int.TryParse(p[i], NumberStyles.Integer, CultureInfo.InvariantCulture, out n) && n >= 0) r[i] = n;
            }
            return r;
        }
        static string[] ParsePre(string v)
        {
            string s = NormalizeVer(v);
            int cut = s.IndexOf('-');
            if (cut < 0) return new string[0];
            string pre = s.Substring(cut + 1);
            int plus = pre.IndexOf('+');
            if (plus >= 0) pre = pre.Substring(0, plus);
            if (pre.Length == 0) return new string[0];
            return pre.Split('.');
        }
        public static int CompareVersions(string a, string b)
        {
            int[] pa = ParseVer(a), pb = ParseVer(b);
            for (int i = 0; i < 3; i++)
            {
                if (pa[i] != pb[i]) return pa[i] < pb[i] ? -1 : 1;
            }
            string[] xa = ParsePre(a), xb = ParsePre(b);
            if (xa.Length == 0 && xb.Length == 0) return 0;
            if (xa.Length == 0) return 1;   // 正式版 > 同号预发布版
            if (xb.Length == 0) return -1;
            int n = Math.Max(xa.Length, xb.Length);
            for (int i = 0; i < n; i++)
            {
                if (i >= xa.Length) return -1;
                if (i >= xb.Length) return 1;
                long na, nb;
                bool ia = long.TryParse(xa[i], NumberStyles.Integer, CultureInfo.InvariantCulture, out na);
                bool ib = long.TryParse(xb[i], NumberStyles.Integer, CultureInfo.InvariantCulture, out nb);
                if (ia && ib) { if (na != nb) return na < nb ? -1 : 1; }
                else if (ia) return -1;
                else if (ib) return 1;
                else { int c = string.CompareOrdinal(xa[i], xb[i]); if (c != 0) return c < 0 ? -1 : 1; }
            }
            return 0;
        }
        public static bool IsVersionLike(string v)
        {
            string s = NormalizeVer(v);
            if (s.Length == 0) return false;
            int cut = s.IndexOf('-');
            string core = cut >= 0 ? s.Substring(0, cut) : s;
            Version tmp;
            if (!Version.TryParse(core, out tmp)) return false;
            if (cut >= 0 && s.Length <= cut + 1) return false;
            return true;
        }

        // ---------------- 检查更新（带重试） ----------------
        static string HttpGetText(string url, int timeoutMs)
        {
            Exception last = null;
            for (int attempt = 0; attempt < 3; attempt++)
            {
                try
                {
                    HttpWebRequest req = (HttpWebRequest)WebRequest.Create(url);
                    req.Method = "GET";
                    req.Timeout = timeoutMs;
                    req.ReadWriteTimeout = timeoutMs;
                    req.Proxy = null;
                    req.AllowAutoRedirect = true;
                    req.KeepAlive = false;
                    req.UserAgent = "ParallelIK-Studio/" + AppConfig.Version;
                    using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                    using (Stream s = resp.GetResponseStream())
                    using (StreamReader sr = new StreamReader(s, Encoding.UTF8))
                        return sr.ReadToEnd();
                }
                catch (Exception ex)
                {
                    last = ex;
                    if (attempt < 2) Thread.Sleep(250 * (attempt + 1));
                }
            }
            throw new Exception(last != null ? last.Message : "未知网络错误");
        }
        static void HttpDownload(string url, string destPath, int timeoutMs)
        {
            Exception last = null;
            for (int attempt = 0; attempt < 3; attempt++)
            {
                string part = destPath + ".part";
                try
                {
                    try { if (File.Exists(part)) File.Delete(part); } catch (Exception) { }
                    HttpWebRequest req = (HttpWebRequest)WebRequest.Create(url);
                    req.Method = "GET";
                    req.Timeout = 15000;
                    req.ReadWriteTimeout = timeoutMs;
                    req.Proxy = null;
                    req.AllowAutoRedirect = true;
                    req.KeepAlive = false;
                    req.UserAgent = "ParallelIK-Studio/" + AppConfig.Version;
                    using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                    using (Stream s = resp.GetResponseStream())
                    using (FileStream fs = new FileStream(part, FileMode.Create, FileAccess.Write, FileShare.None))
                    {
                        byte[] buf = new byte[65536];
                        int n;
                        while ((n = s.Read(buf, 0, buf.Length)) > 0) fs.Write(buf, 0, n);
                    }
                    if (File.Exists(destPath)) File.Delete(destPath);
                    File.Move(part, destPath);
                    return;
                }
                catch (Exception ex)
                {
                    last = ex;
                    try { if (File.Exists(part)) File.Delete(part); } catch (Exception) { }
                    if (attempt < 2) Thread.Sleep(300 * (attempt + 1));
                }
            }
            throw new Exception(last != null ? last.Message : "未知网络错误");
        }
        public static CheckResult Check()
        {
            CheckResult res = new CheckResult();
            res.Current = AppConfig.Version;
            string feed = (AppConfig.FeedUrl ?? "").Trim();
            string text = "";
            string feedErr = "";
            if (feed.Length > 0)
            {
                try
                {
                    text = HttpGetText(feed, 12000);
                    res.IsRemote = true;
                    res.Source = "更新源 " + feed;
                }
                catch (Exception ex) { feedErr = ex.Message; text = ""; }
            }
            if (text.Length == 0)
            {
                res.IsRemote = false;
                string dir = ReleaseDir;
                res.RelDir = dir;
                if (dir.Length == 0)
                {
                    res.Error = feedErr.Length > 0 ? ("访问更新源失败：" + feedErr + "；且未找到本地发布目录") : ("未找到本地发布目录（可在 config.txt 设置 releaseDir，默认 <工程目录>\\" + (AppConfig.IsBeta ? "releases-beta" : "releases") + "）");
                    return res;
                }
                if (!Directory.Exists(dir))
                {
                    res.Error = feedErr.Length > 0 ? ("访问更新源失败：" + feedErr + "；本地发布目录不存在（" + dir + "）") : ("发布目录不存在：" + dir + "（请检查 config.txt 的 releaseDir）");
                    return res;
                }
                string mp = Path.Combine(dir, "manifest.json");
                string lp = Path.Combine(dir, "latest.json");
                try
                {
                    if (File.Exists(mp)) text = File.ReadAllText(mp, Encoding.UTF8);
                    else if (File.Exists(lp)) text = File.ReadAllText(lp, Encoding.UTF8);
                }
                catch (Exception ex) { res.Error = "读取发布清单失败：" + ex.Message; return res; }
                if (text.Length == 0)
                {
                    res.Error = feedErr.Length > 0
                        ? ("访问更新源失败：" + feedErr + "；本地发布目录也没有清单（" + dir + "）")
                        : ("未找到发布清单：请确认 " + dir + " 内有 manifest.json / latest.json");
                    return res;
                }
                res.Source = "本地发布目录 " + dir;
            }
            try { ParseFeed(text, res); }
            catch (Exception ex) { res.Error = "解析发布清单失败：" + ex.Message; return res; }
            if (res.Latest.Length == 0) { res.Error = "发布清单中没有 latest 版本号（来源：" + res.Source + "）"; return res; }
            res.Ok = true;
            return res;
        }
        static void ParseFeed(string text, CheckResult res)
        {
            JavaScriptSerializer ser = new JavaScriptSerializer();
            ser.MaxJsonLength = int.MaxValue;
            Dictionary<string, object> root = ser.DeserializeObject(text) as Dictionary<string, object>;
            if (root == null) throw new Exception("不是有效的 JSON 对象");
            object v;
            if (root.TryGetValue("latest", out v) && v != null) res.Latest = NormalizeVer(Convert.ToString(v, CultureInfo.InvariantCulture));
            if (root.TryGetValue("cadence_days", out v) && v != null)
            {
                int cd;
                if (int.TryParse(Convert.ToString(v, CultureInfo.InvariantCulture), out cd) && cd > 0) res.CadenceDays = cd;
            }
            if (root.TryGetValue("next_release_date", out v) && v != null) res.NextReleaseDate = Convert.ToString(v, CultureInfo.InvariantCulture).Trim();
            if (root.TryGetValue("updated_at", out v) && v != null) res.UpdatedAt = Convert.ToString(v, CultureInfo.InvariantCulture).Trim();
            List<ReleaseInfo> list = new List<ReleaseInfo>();
            if (root.TryGetValue("releases", out v) && v != null && !(v is string))
            {
                System.Collections.IEnumerable en = v as System.Collections.IEnumerable;
                if (en != null)
                {
                    foreach (object it in en)
                    {
                        Dictionary<string, object> d = it as Dictionary<string, object>;
                        if (d == null) continue;
                        ReleaseInfo r = ParseRelease(d);
                        if (r.Version.Length > 0) list.Add(r);
                    }
                }
            }
            ReleaseInfo latestEntry = null;
            if (root.TryGetValue("release", out v) && v != null)
            {
                Dictionary<string, object> d = v as Dictionary<string, object>;
                if (d != null) latestEntry = ParseRelease(d);
            }
            if (latestEntry == null)
            {
                for (int i = 0; i < list.Count; i++)
                {
                    if (CompareVersions(list[i].Version, res.Latest) == 0) { latestEntry = list[i]; break; }
                }
            }
            if (latestEntry == null && list.Count > 0) latestEntry = list[0];
            res.Releases = list;
            if (latestEntry != null)
            {
                if (res.Latest.Length == 0) res.Latest = latestEntry.Version;
                res.ReleaseDate = latestEntry.Date;
                res.Title = latestEntry.Title;
                res.Notes = latestEntry.Notes;
                res.File = latestEntry.File.Length > 0 ? latestEntry.File : latestEntry.Url;
                res.Url = latestEntry.Url;
                res.Size = latestEntry.Size;
                res.Sha256 = (latestEntry.Sha256 ?? "").ToLowerInvariant();
            }
        }
        static ReleaseInfo ParseRelease(Dictionary<string, object> d)
        {
            ReleaseInfo r = new ReleaseInfo();
            object v;
            if (d.TryGetValue("version", out v) && v != null) r.Version = NormalizeVer(Convert.ToString(v, CultureInfo.InvariantCulture));
            if (d.TryGetValue("date", out v) && v != null) r.Date = Convert.ToString(v, CultureInfo.InvariantCulture).Trim();
            if (d.TryGetValue("title", out v) && v != null) r.Title = Convert.ToString(v, CultureInfo.InvariantCulture);
            if (d.TryGetValue("notes", out v) && v != null) r.Notes = Convert.ToString(v, CultureInfo.InvariantCulture);
            if (d.TryGetValue("file", out v) && v != null) r.File = Convert.ToString(v, CultureInfo.InvariantCulture).Trim();
            if (d.TryGetValue("url", out v) && v != null) r.Url = Convert.ToString(v, CultureInfo.InvariantCulture).Trim();
            if (d.TryGetValue("sha256", out v) && v != null) r.Sha256 = Convert.ToString(v, CultureInfo.InvariantCulture).Trim().ToLowerInvariant();
            if (d.TryGetValue("size", out v) && v != null)
            {
                long sz;
                if (long.TryParse(Convert.ToString(v, CultureInfo.InvariantCulture), out sz)) r.Size = sz;
            }
            return r;
        }

        // ---------------- 安装包地址 / 校验 / 安装 ----------------
        public static string PackageUrl(CheckResult c)
        {
            if (c == null) return "";
            if (c.Url != null && (c.Url.StartsWith("http://", StringComparison.OrdinalIgnoreCase) || c.Url.StartsWith("https://", StringComparison.OrdinalIgnoreCase))) return c.Url;
            string rel = (c.File != null && c.File.Length > 0) ? c.File : (c.Url ?? "");
            string feed = (AppConfig.FeedUrl ?? "").Trim();
            if (feed.StartsWith("http://", StringComparison.OrdinalIgnoreCase) || feed.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
            {
                int cut = feed.LastIndexOf('/');
                string baseUrl = cut >= 0 ? feed.Substring(0, cut + 1) : feed + "/";
                return baseUrl + rel.TrimStart('/');
            }
            return rel;
        }
        public static string PackageLocalPath(CheckResult c)
        {
            string rel = (c.File != null && c.File.Length > 0) ? c.File : (c.Url ?? "");
            return Path.Combine(c.RelDir, rel.Replace('/', Path.DirectorySeparatorChar));
        }
        public static string Sha256OfFile(string path)
        {
            using (FileStream fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
            using (SHA256 sha = SHA256.Create())
            {
                byte[] h = sha.ComputeHash(fs);
                StringBuilder sb = new StringBuilder(h.Length * 2);
                for (int i = 0; i < h.Length; i++) sb.Append(h[i].ToString("x2", CultureInfo.InvariantCulture));
                return sb.ToString();
            }
        }
        public static string Install(CheckResult c)
        {
            if (c == null || !c.Ok || c.Latest.Length == 0) throw new Exception("没有可安装的版本（请先点「检查更新」）");
            if (CompareVersions(c.Latest, AppConfig.Version) <= 0) throw new Exception("最新版本 v" + c.Latest + " 不高于当前版本 v" + AppConfig.Version + "，无需安装");
            if (string.IsNullOrEmpty(c.Sha256) || c.Sha256.Length != 64) throw new Exception("发布清单缺少有效的 sha256 校验值，无法校验安装包完整性，已中止安装");
            if (c.Size <= 0) throw new Exception("发布清单缺少安装包大小（size），无法校验安装包完整性，已中止安装");
            string ver = NormalizeVer(c.Latest);
            string baseDir = VersionsDir;
            Directory.CreateDirectory(baseDir);
            string vdir = Path.Combine(baseDir, "v" + ver);
            string uniq = Guid.NewGuid().ToString("N").Substring(0, 8);
            // 临时目录放在版本库同卷（%LOCALAPPDATA%\ParallelIK\versions\.stage_…），保证最后一步目录改名是原子操作
            string stage = Path.Combine(baseDir, ".stage_" + ver + "_" + uniq);
            Directory.CreateDirectory(stage);
            try
            {
                string pkg;
                if (c.IsRemote)
                {
                    string pkgUrl = PackageUrl(c);
                    if (pkgUrl.Length == 0) throw new Exception("发布清单缺少安装包地址（file / url）");
                    pkg = Path.Combine(stage, "package.zip");
                    HttpDownload(pkgUrl, pkg, 120000);
                }
                else
                {
                    pkg = PackageLocalPath(c);
                    if (!File.Exists(pkg)) throw new Exception("找不到安装包：" + pkg);
                }
                FileInfo fi = new FileInfo(pkg);
                if (fi.Length != c.Size) throw new Exception("安装包大小校验失败（清单 " + c.Size.ToString(CultureInfo.InvariantCulture) + " 字节，实际 " + fi.Length.ToString(CultureInfo.InvariantCulture) + " 字节），已中止安装");
                string got = Sha256OfFile(pkg);
                if (!string.Equals(got, c.Sha256, StringComparison.OrdinalIgnoreCase))
                    throw new Exception("SHA-256 校验失败（清单 " + c.Sha256 + "，实际 " + got + "），已中止安装");
                string extractDir = Path.Combine(stage, "extract");
                ZipFile.ExtractToDirectory(pkg, extractDir);
                string exeName = AppConfig.ExeName;
                string srcExe = Path.Combine(Path.Combine(extractDir, "ParallelIK-Studio"), exeName);
                if (!File.Exists(srcExe)) srcExe = Path.Combine(extractDir, exeName);
                if (!File.Exists(srcExe))
                {
                    string[] found = Directory.GetFiles(extractDir, exeName, SearchOption.AllDirectories);
                    if (found.Length > 0) srcExe = found[0];
                }
                if (!File.Exists(srcExe)) throw new Exception("安装包里没有 " + exeName);
                string buildDir = Path.Combine(stage, "build");
                Directory.CreateDirectory(buildDir);
                string newExe = Path.Combine(buildDir, exeName);
                File.Copy(srcExe, newExe, true);
                if (!File.Exists(newExe) || new FileInfo(newExe).Length <= 0) throw new Exception("解压后的 " + exeName + " 为空或不存在");
                string srcReadme = Path.Combine(Path.GetDirectoryName(srcExe), "使用说明.txt");
                if (File.Exists(srcReadme)) { try { File.Copy(srcReadme, Path.Combine(buildDir, "使用说明.txt"), true); } catch (Exception) { } }
                try
                {
                    StringBuilder meta = new StringBuilder();
                    meta.AppendLine("{");
                    meta.AppendLine("  \"channel\": \"" + AppConfig.Channel + "\",");
                    meta.AppendLine("  \"version\": \"" + ver + "\",");
                    meta.AppendLine("  \"installed_at\": \"" + DateTime.Now.ToString("yyyy-MM-ddTHH:mm:sszzz", CultureInfo.InvariantCulture) + "\",");
                    meta.AppendLine("  \"date\": \"" + (c.ReleaseDate ?? "") + "\",");
                    meta.AppendLine("  \"sha256\": \"" + Sha256OfFile(newExe) + "\",");
                    meta.AppendLine("  \"source\": \"" + (c.Source ?? "").Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"");
                    meta.AppendLine("}");
                    File.WriteAllText(Path.Combine(buildDir, "installed.json"), meta.ToString(), new UTF8Encoding(false));
                }
                catch (Exception) { }
                // 原子落位：已有同版本目录先改名备份，再把 build 改名为 v<ver>；失败则回滚
                string oldDir = null;
                if (Directory.Exists(vdir))
                {
                    oldDir = Path.Combine(baseDir, ".old_" + ver + "_" + uniq);
                    try { Directory.Move(vdir, oldDir); }
                    catch (Exception ex) { throw new Exception("目标版本目录正在运行或被占用，无法替换：" + vdir + "（" + ex.Message + "）"); }
                }
                try
                {
                    Directory.Move(buildDir, vdir);
                }
                catch (Exception ex)
                {
                    if (oldDir != null) { try { Directory.Move(oldDir, vdir); } catch (Exception) { } }
                    throw new Exception("写入本地版本库失败：" + ex.Message + (oldDir != null ? "（已回滚原版本目录）" : ""));
                }
                if (oldDir != null) { try { Directory.Delete(oldDir, true); } catch (Exception) { } }
                return Path.Combine(vdir, AppConfig.ExeName);
            }
            finally
            {
                try { if (Directory.Exists(stage)) Directory.Delete(stage, true); } catch (Exception) { }
            }
        }

        // ---------------- 版本库 ----------------
        public static List<string> ListInstalled()
        {
            List<string> res = new List<string>();
            try
            {
                string baseDir = VersionsDir;
                if (!Directory.Exists(baseDir)) return res;
                foreach (string d in Directory.GetDirectories(baseDir))
                {
                    string name = Path.GetFileName(d);
                    if (name.StartsWith(".")) continue;
                    string ver = NormalizeVer(name);
                    if (!IsVersionLike(ver)) continue;
                    if (IsInstalled(ver)) res.Add(ver);
                }
                res.Sort(delegate(string a, string b) { return CompareVersions(b, a); });
            }
            catch (Exception) { }
            return res;
        }

        // 切换版本后的重启器：用隐藏 PowerShell 等待旧进程完全退出（单实例 Mutex 释放）后再由 ShellExecute 启动新版本。
        // 旧实现用固定 3 s 延迟（ping）：若旧实例退出稍慢，新实例启动时会撞上旧 Mutex，
        // 把唤醒事件发给正在退出的旧实例后自己直接退出 → 升级后没有任何进程在运行。
        static string PsQuote(string s) { return "'" + (s ?? "").Replace("'", "''") + "'"; }
        public static void ScheduleLaunch(string exePath, string args, int maxWaitSeconds)
        {
            ScheduleLaunchForPid(Process.GetCurrentProcess().Id, exePath, args, maxWaitSeconds);
        }
        // oldPid 参数单独拆出：单元测试可传入任意「旧进程」PID 验证等待退出 / 超时强杀逻辑
        public static void ScheduleLaunchForPid(int oldPid, string exePath, string args, int maxWaitSeconds)
        {
            if (!File.Exists(exePath)) throw new Exception("找不到可执行文件：" + exePath);
            int waitSec = Math.Max(2, maxWaitSeconds);
            string argLine = (args ?? "").Trim();
            StringBuilder ps = new StringBuilder();
            ps.Append("$oldPid=" + oldPid.ToString(CultureInfo.InvariantCulture) + ";");
            ps.Append("$deadline=(Get-Date).AddSeconds(" + waitSec.ToString(CultureInfo.InvariantCulture) + ");");
            ps.Append("while ($true) {");
            ps.Append(" $p = Get-Process -Id $oldPid -ErrorAction SilentlyContinue;");
            ps.Append(" if (-not $p) { break }");
            ps.Append(" if ((Get-Date) -ge $deadline) { try { Stop-Process -Id $oldPid -Force -ErrorAction SilentlyContinue } catch {}; break }");
            ps.Append(" Start-Sleep -Milliseconds 150");
            ps.Append("};");
            ps.Append("Start-Sleep -Milliseconds 350;");
            ps.Append("Start-Process -FilePath " + PsQuote(exePath));
            if (argLine.Length > 0) ps.Append(" -ArgumentList " + PsQuote(argLine));
            ps.Append(";");
            string enc = Convert.ToBase64String(Encoding.Unicode.GetBytes(ps.ToString()));
            string workDir = "";
            try { workDir = Path.GetDirectoryName(exePath); } catch (Exception) { }
            ProcUtil.StartHidden("powershell.exe", "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -EncodedCommand " + enc, workDir);
        }

        static string CleanInlineMd(string s)
        {
            if (s == null) return "";
            return s.Replace("**", "").Replace("`", "").Trim();
        }
        public static string NotesSummary(string notes)
        {
            if (string.IsNullOrEmpty(notes)) return "";
            string[] lines = notes.Replace("\r", "").Split('\n');
            string fallback = "";
            for (int i = 0; i < lines.Length; i++)
            {
                string raw = lines[i].Trim();
                if (raw.Length == 0 || raw.StartsWith("#")) continue;
                bool bullet = raw.StartsWith("-") || raw.StartsWith("*") || raw.StartsWith("•");
                string l = CleanInlineMd(raw.TrimStart('-', '*', '•', ' '));
                if (l.Length == 0) continue;
                if (bullet) return l;
                if (fallback.Length == 0) fallback = l;
            }
            return fallback;
        }
    }

    class CardPanel : Panel
    {
        public Color BorderColor = Color.FromArgb(27, 40, 58);
        public CardPanel() { BackColor = Color.FromArgb(15, 23, 36); SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true); }
        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            using (Pen pen = new Pen(BorderColor, 1)) e.Graphics.DrawRectangle(pen, 0, 0, Width - 1, Height - 1);
        }
    }

    // ======================================================================
    // 主窗体 · 本地桌面软件模式（v2.2.0）
    //   1 本机计算服务 + 本地模式说明 + 系统信息
    //   2 桌面工作台（Edge/Chrome --app 应用窗口，仅本地）
    //   3 版本与更新（本地软件管理）
    //   4 运行日志
    // ======================================================================
    class MainForm : Form
    {
        static readonly Color CBg = Color.FromArgb(8, 13, 21);
        static readonly Color CCard = Color.FromArgb(15, 23, 36);
        static readonly Color CBorder = Color.FromArgb(27, 40, 58);
        static readonly Color CText = Color.FromArgb(233, 241, 251);
        static readonly Color CSub = Color.FromArgb(142, 163, 186);
        static readonly Color CAccent = Color.FromArgb(62, 198, 242);
        static readonly Color COk = Color.FromArgb(52, 211, 153);
        static readonly Color CWarn = Color.FromArgb(245, 185, 66);
        static readonly Color CErr = Color.FromArgb(255, 92, 122);

        const int W = 780, H = 664;
        Label lblHeadBadge;
        Label lblDotSvc, lblSvcName, lblSvcState, lblSvcDetail, lblSys;
        LinkLabel llDir;
        Button btnRestart;
        Label lblDotApp, lblAppState, lblAppDesc;
        Button btnBig, btnFront;
        // ---- 版本与更新（本地软件管理）----
        Label lblUpdDot, lblUpdState, lblUpdInfo, lblUpdNotes, lblUpdSource;
        Button btnCheckUpd, btnUpdInstall, btnSwitchVer, btnOpenLib, btnPromote;
        ComboBox cboInstalled;
        volatile bool _updBusy = false;
        ReleaseManager.CheckResult _updResult = null;
        DateTime _updLastAutoUtc = DateTime.MinValue;
        DateTime _updNextDateParsed = DateTime.MinValue;
        bool _updHasNextDate = false;
        DateTime _updInfoDay = DateTime.MinValue;
        DateTime _appOpenedAt = DateTime.MinValue;
        TextBox txtLog;
        NotifyIcon notifyIcon;
        System.Windows.Forms.Timer timer;
        DateTime _lastCheck = DateTime.MinValue;
        int _checking = 0;
        bool _exiting = false;
        bool _trayHintShown = false;
        bool _promoteBusy = false;
        bool _startMin = false;
        bool _startOpen = false;
        DateTime _lastAutoRestartUtc = DateTime.MinValue;
        int _autoRestartCount = 0;
        EventWaitHandle _wakeEvent = null;
        Thread _wakeThread = null;
        string _cpuText = "";

        public MainForm(bool startMin, bool startOpen)
        {
            _startMin = startMin;
            _startOpen = startOpen;
            Text = "ParallelIK Studio · 桌面端 · " + AppConfig.ChannelLabel + " v" + AppConfig.Version;
            AutoScaleMode = AutoScaleMode.None;
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            Font = new Font("Microsoft YaHei UI", 9F, FontStyle.Regular, GraphicsUnit.Point);
            ClientSize = new Size(W, H);
            MinimumSize = Size;
            MaximumSize = Size;
            StartPosition = FormStartPosition.Manual;
            try
            {
                Rectangle wa = Screen.PrimaryScreen.WorkingArea;
                Location = new Point(wa.Left + Math.Max(0, (wa.Width - Width) / 2), wa.Top + Math.Max(0, (wa.Height - Height) / 2));
            }
            catch (Exception) { StartPosition = FormStartPosition.CenterScreen; }
            BackColor = CBg;
            ForeColor = CText;
            DoubleBuffered = true;
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch (Exception) { }
            try { _cpuText = "CPU：" + SysInfo.CpuName() + " · " + SysInfo.Cores.ToString(CultureInfo.InvariantCulture) + " 逻辑核"; } catch (Exception) { _cpuText = "CPU：未知"; }

            BuildUi();
            SetupTray();

            try
            {
                _wakeEvent = new EventWaitHandle(false, EventResetMode.AutoReset, AppConfig.IsBeta ? "ParallelIKStudio_Beta_ShowMain" : "ParallelIKStudio_ShowMain");
                _wakeThread = new Thread(WakeLoop);
                _wakeThread.IsBackground = true;
                _wakeThread.Start();
            }
            catch (Exception) { }

            timer = new System.Windows.Forms.Timer();
            timer.Interval = 500;
            timer.Tick += delegate { OnTick(); };
            timer.Start();
            _updLastAutoUtc = DateTime.UtcNow;
        }

        // ---------------- UI 构造 ----------------
        Label MakeLabel(string text, int x, int y, int w, int h, float size, bool bold, Color color)
        {
            Label l = new Label();
            l.Text = text; l.Location = new Point(x, y); l.Size = new Size(w, h);
            l.Font = new Font("Microsoft YaHei UI", size, bold ? FontStyle.Bold : FontStyle.Regular, GraphicsUnit.Point);
            l.ForeColor = color; l.BackColor = Color.Transparent; l.AutoSize = false;
            l.TextAlign = ContentAlignment.MiddleLeft;
            return l;
        }
        Button MakeBtn(string text, int x, int y, int w, int h, bool primary, float size)
        {
            Button b = new Button();
            b.Text = text; b.Location = new Point(x, y); b.Size = new Size(w, h);
            b.FlatStyle = FlatStyle.Flat;
            b.Font = new Font("Microsoft YaHei UI", size, primary ? FontStyle.Bold : FontStyle.Regular, GraphicsUnit.Point);
            b.UseVisualStyleBackColor = false;
            b.Cursor = Cursors.Hand;
            b.TabStop = false;
            if (primary)
            {
                b.BackColor = CAccent; b.ForeColor = Color.FromArgb(3, 20, 31);
                b.FlatAppearance.BorderSize = 0; b.FlatAppearance.MouseOverBackColor = Color.FromArgb(85, 208, 248);
            }
            else
            {
                b.BackColor = Color.FromArgb(19, 30, 46); b.ForeColor = CText;
                b.FlatAppearance.BorderColor = Color.FromArgb(39, 58, 82); b.FlatAppearance.BorderSize = 1;
                b.FlatAppearance.MouseOverBackColor = Color.FromArgb(24, 38, 58);
            }
            return b;
        }
        Panel Sep(int x, int y, int w) { Panel p = new Panel(); p.Location = new Point(x, y); p.Size = new Size(w, 1); p.BackColor = CBorder; return p; }

        void BuildUi()
        {
            Controls.Add(MakeLabel("ParallelIK Studio", 22, 12, 360, 30, 15F, true, AppConfig.IsBeta ? CWarn : CText));
            Controls.Add(MakeLabel("桌面软件模式 · " + AppConfig.ChannelLabel + " v" + AppConfig.Version + " · 仅本地运行：本机计算服务 127.0.0.1:" + AppConfig.Port + " + 独立应用窗口（无公网隧道 / 无浏览器配对）", 23, 42, 668, 18, 8.5F, false, CSub));
            if (AppConfig.IsBeta) Controls.Add(MakeLabel("BETA", 166, 17, 50, 18, 8F, true, CWarn));
            lblHeadBadge = MakeLabel("● 本机服务启动中", 598, 18, 160, 26, 9F, true, CWarn);
            lblHeadBadge.TextAlign = ContentAlignment.MiddleRight;
            Controls.Add(lblHeadBadge);

            // ---- 卡片 1：本机计算服务 + 本地模式 ----
            CardPanel c1 = new CardPanel(); c1.Location = new Point(20, 72); c1.Size = new Size(W - 40, 118); Controls.Add(c1);
            lblDotSvc = MakeLabel("●", 12, 10, 14, 20, 9F, true, CSub); c1.Controls.Add(lblDotSvc);
            lblSvcName = MakeLabel("本机计算服务（127.0.0.1:" + AppConfig.Port + "）", 28, 10, 380, 20, 9.75F, true, CText); c1.Controls.Add(lblSvcName);
            lblSvcState = MakeLabel("检测中…", 420, 10, 212, 20, 9F, true, CSub); lblSvcState.TextAlign = ContentAlignment.MiddleRight; c1.Controls.Add(lblSvcState);
            btnRestart = MakeBtn("重启", 642, 6, 74, 26, false, 8.5F);
            btnRestart.Click += delegate { RestartBackend(); };
            c1.Controls.Add(btnRestart);
            lblSvcDetail = MakeLabel("计算服务目录：检测中…", 28, 33, 540, 18, 8F, false, CSub);
            lblSvcDetail.AutoEllipsis = true; c1.Controls.Add(lblSvcDetail);
            llDir = new LinkLabel();
            llDir.Text = "更改目录…"; llDir.Location = new Point(626, 32); llDir.Size = new Size(90, 18);
            llDir.Font = new Font("Microsoft YaHei UI", 8F, FontStyle.Regular, GraphicsUnit.Point);
            llDir.LinkColor = CAccent; llDir.ActiveLinkColor = CAccent; llDir.LinkBehavior = LinkBehavior.HoverUnderline;
            llDir.BackColor = Color.Transparent; llDir.TextAlign = ContentAlignment.MiddleRight;
            llDir.LinkClicked += delegate { PickStudioDir(); };
            c1.Controls.Add(llDir);
            c1.Controls.Add(Sep(12, 56, 704));
            c1.Controls.Add(MakeLabel("● 本地软件模式：仅本机运行 —— 无公网隧道、无 8762 桥接配对、无浏览器打开入口；模型与计算数据均不出本机。", 14, 62, 712, 18, 8.5F, true, COk));
            lblSys = MakeLabel(_cpuText, 14, 86, 712, 18, 8F, false, CSub);
            lblSys.AutoEllipsis = true;
            c1.Controls.Add(lblSys);

            // ---- 卡片 2：桌面工作台（本地应用窗口）----
            CardPanel c2 = new CardPanel(); c2.Location = new Point(20, 200); c2.Size = new Size(W - 40, 112); Controls.Add(c2);
            lblDotApp = MakeLabel("●", 12, 8, 14, 20, 9F, true, CSub); c2.Controls.Add(lblDotApp);
            c2.Controls.Add(MakeLabel("桌面工作台（本地应用窗口）", 28, 8, 300, 20, 9.5F, true, CText));
            lblAppState = MakeLabel("未打开", 300, 8, 440, 20, 9F, true, CSub); lblAppState.TextAlign = ContentAlignment.MiddleRight; c2.Controls.Add(lblAppState);
            btnBig = MakeBtn("▶ 打开 ParallelIK Studio 桌面工作台", 12, 32, 484, 44, true, 11.5F);
            btnBig.Click += delegate { OpenStudioApp(); };
            c2.Controls.Add(btnBig);
            btnFront = MakeBtn("置前 / 还原已有窗口", 506, 32, 242, 44, false, 9F);
            btnFront.Click += delegate { BringAppWindowFront(); };
            c2.Controls.Add(btnFront);
            lblAppDesc = MakeLabel("Edge / Chrome --app 独立窗口（无地址栏/标签页、独立 Profile），直连 127.0.0.1:" + AppConfig.Port + "；关闭本面板仅驻留系统托盘继续守护。", 14, 84, 712, 18, 8F, false, CSub);
            lblAppDesc.AutoEllipsis = true;
            c2.Controls.Add(lblAppDesc);

            // ---- 卡片 3：版本与更新（本地软件管理 · 双周发布生态）----
            CardPanel c3 = new CardPanel(); c3.Location = new Point(20, 322); c3.Size = new Size(W - 40, 112); Controls.Add(c3);
            lblUpdDot = MakeLabel("●", 12, 8, 14, 20, 9F, true, CSub); c3.Controls.Add(lblUpdDot);
            c3.Controls.Add(MakeLabel("版本与更新（" + (AppConfig.IsBeta ? "内测通道" : "发布通道") + " · 双周发布）", 28, 8, 232, 20, 9.5F, true, CText));
            lblUpdState = MakeLabel("正在读取发布清单…", 260, 8, 238, 20, 8.5F, true, CSub);
            lblUpdState.AutoEllipsis = true;
            c3.Controls.Add(lblUpdState);
            btnCheckUpd = MakeBtn("检查更新", 504, 5, 86, 26, false, 8.5F);
            btnCheckUpd.Click += delegate { CheckUpdatesAsync(true); };
            c3.Controls.Add(btnCheckUpd);
            btnUpdInstall = MakeBtn("下载并安装更新", 596, 5, 132, 26, true, 8.5F);
            btnUpdInstall.Enabled = false;
            btnUpdInstall.Click += delegate { OnUpdateInstallClick(); };
            c3.Controls.Add(btnUpdInstall);
            lblUpdInfo = MakeLabel("正在检测发布目录与本地版本库…", 14, 34, 712, 18, 8F, false, CSub);
            lblUpdInfo.AutoEllipsis = true;
            c3.Controls.Add(lblUpdInfo);
            lblUpdNotes = MakeLabel("最新说明：—", 14, 60, 322, 18, 8F, false, CSub);
            lblUpdNotes.AutoEllipsis = true;
            c3.Controls.Add(lblUpdNotes);
            c3.Controls.Add(MakeLabel("版本库", 336, 60, 42, 18, 8F, false, CSub));
            cboInstalled = new ComboBox();
            cboInstalled.Location = new Point(376, 56); cboInstalled.Size = new Size(124, 24);
            cboInstalled.DropDownStyle = ComboBoxStyle.DropDownList;
            cboInstalled.FlatStyle = FlatStyle.Flat;
            cboInstalled.Font = new Font("Consolas", 8.75F, FontStyle.Regular, GraphicsUnit.Point);
            cboInstalled.BackColor = Color.FromArgb(10, 17, 27); cboInstalled.ForeColor = CText;
            c3.Controls.Add(cboInstalled);
            btnSwitchVer = MakeBtn("切换并重启", 504, 56, 90, 24, false, 8.5F);
            btnSwitchVer.Click += delegate { OnSwitchClick(); };
            c3.Controls.Add(btnSwitchVer);
            btnOpenLib = MakeBtn("打开版本库", 600, 56, 128, 24, false, 8.5F);
            btnOpenLib.Click += delegate { OpenVersionsDir(); };
            c3.Controls.Add(btnOpenLib);
            lblUpdSource = MakeLabel("更新源：检测中…", 14, 86, 712, 16, 7.75F, false, CSub);
            lblUpdSource.AutoEllipsis = true;
            c3.Controls.Add(lblUpdSource);

            // ---- 卡片 4：运行日志 ----
            CardPanel c4 = new CardPanel(); c4.Location = new Point(20, 442); c4.Size = new Size(W - 40, 178); Controls.Add(c4);
            c4.Controls.Add(MakeLabel("运行日志（完整日志写入 " + (AppConfig.IsBeta ? "%APPDATA%\\ParallelIK\\Beta\\ComputeRunner\\studio.log" : "%APPDATA%\\ParallelIK\\ComputeRunner\\studio.log") + "）", 12, 6, 560, 18, 8.5F, true, CSub));
            if (AppConfig.IsBeta)
            {
                btnPromote = MakeBtn("同步到发布版…", 600, 2, 118, 24, false, 8F);
                btnPromote.Click += delegate { OnPromoteClick(); };
                c4.Controls.Add(btnPromote);
            }
            txtLog = new TextBox();
            txtLog.Location = new Point(10, 26); txtLog.Size = new Size(714, 142);
            txtLog.Multiline = true; txtLog.ReadOnly = true; txtLog.ScrollBars = ScrollBars.Vertical;
            txtLog.BorderStyle = BorderStyle.None; txtLog.BackColor = Color.FromArgb(10, 17, 27); txtLog.ForeColor = Color.FromArgb(166, 184, 207);
            txtLog.Font = new Font("Microsoft YaHei UI", 8.25F, FontStyle.Regular, GraphicsUnit.Point);
            txtLog.TabStop = false;
            c4.Controls.Add(txtLog);

            Controls.Add(MakeLabel("关闭主窗口将最小化到系统托盘继续运行；右键托盘图标可退出（退出时会停止本软件启动的本机计算服务）。", 22, 632, 736, 18, 8F, false, CSub));
        }

        // ---------------- 版本与更新（本地软件管理）----------------
        void SetUpdStatus(Color c, string text)
        {
            try
            {
                if (lblUpdDot != null && !lblUpdDot.IsDisposed) lblUpdDot.ForeColor = c;
                if (lblUpdState != null && !lblUpdState.IsDisposed) { lblUpdState.ForeColor = c; lblUpdState.Text = text; }
            }
            catch (Exception) { }
        }
        void CheckUpdatesAsync(bool manual)
        {
            if (_updBusy) return;
            _updBusy = true;
            if (manual)
            {
                SetUpdStatus(CSub, "正在检查更新…");
                try { btnCheckUpd.Enabled = false; } catch (Exception) { }
            }
            ThreadPool.QueueUserWorkItem(delegate
            {
                ReleaseManager.CheckResult r = null;
                try { r = ReleaseManager.Check(); }
                catch (Exception ex) { r = new ReleaseManager.CheckResult(); r.Current = AppConfig.Version; r.Error = ex.Message; }
                try
                {
                    BeginInvoke((MethodInvoker)delegate
                    {
                        _updBusy = false;
                        try { btnCheckUpd.Enabled = true; } catch (Exception) { }
                        ApplyUpdateResult(r, manual);
                    });
                }
                catch (Exception) { _updBusy = false; }
            });
        }
        void ApplyUpdateResult(ReleaseManager.CheckResult r, bool manual)
        {
            _updResult = r;
            _updHasNextDate = false;
            _updNextDateParsed = DateTime.MinValue;
            if (r == null || !r.Ok)
            {
                string err = (r != null && r.Error != null) ? r.Error : "未知错误";
                SetUpdStatus(CWarn, "未找到发布清单");
                try { btnUpdInstall.Enabled = false; btnUpdInstall.Text = "下载并安装更新"; } catch (Exception) { }
                try { lblUpdInfo.Text = "检查失败：" + Truncate(err, 90); } catch (Exception) { }
                try { lblUpdSource.Text = "请确认 工程目录\\" + (AppConfig.IsBeta ? "releases-beta" : "releases") + " 内有 manifest.json，或在 config.txt 设置 releaseDir / feedUrl"; } catch (Exception) { }
                Log("检查更新失败：" + err);
                if (manual) MessageBox.Show(this, err, "检查更新", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            if (!string.IsNullOrEmpty(r.NextReleaseDate))
            {
                DateTime nd;
                if (DateTime.TryParseExact(r.NextReleaseDate, "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out nd)) { _updNextDateParsed = nd; _updHasNextDate = true; }
            }
            RefreshUpdateUi();
            if (r.HasUpdate)
            {
                Log("检查更新：发现新版本 v" + r.Latest + "（当前 v" + r.Current + "，发布日期 " + r.ReleaseDate + "，来源：" + r.Source + "）");
            }
            else
            {
                Log("检查更新：已是最新版本 v" + r.Current + "（最新发布 v" + r.Latest + " · " + r.ReleaseDate + "，来源：" + r.Source + "）");
                if (manual) { try { notifyIcon.ShowBalloonTip(1800, "ParallelIK Studio", "已是最新版本 v" + r.Current + "（下次计划发布：" + r.NextReleaseDate + "）", ToolTipIcon.Info); } catch (Exception) { } }
            }
        }
        void RefreshUpdateUi()
        {
            ReleaseManager.CheckResult r = _updResult;
            if (r == null || !r.Ok) return;
            bool has = r.HasUpdate;
            bool inLib = ReleaseManager.IsInstalled(r.Latest);
            if (has) SetUpdStatus(CAccent, "发现新版本 v" + r.Latest + "（当前 v" + r.Current + "）" + (inLib ? " · 已安装" : ""));
            else SetUpdStatus(COk, "已是最新版本 · v" + r.Current);
            try
            {
                btnUpdInstall.Enabled = has && !_updBusy;
                btnUpdInstall.Text = !has ? "下载并安装更新" : (inLib ? ("切换到 v" + r.Latest) : "下载并安装更新");
            }
            catch (Exception) { }
            UpdateUpdInfoLine();
            try
            {
                lblUpdSource.Text = "更新源：" + r.Source + " · 安装前强制校验文件大小与 SHA-256 · 版本库：" + ReleaseManager.VersionsDir;
            }
            catch (Exception) { }
            try
            {
                string sum = ReleaseManager.NotesSummary(r.Notes);
                if (sum.Length == 0) sum = "（本次发布说明为空）";
                lblUpdNotes.Text = "最新说明：" + sum;
            }
            catch (Exception) { }
            RefreshInstalledCombo("");
        }
        void UpdateUpdInfoLine()
        {
            try
            {
                if (lblUpdInfo == null || lblUpdInfo.IsDisposed) return;
                ReleaseManager.CheckResult r = _updResult;
                if (r == null || !r.Ok) return;
                string s = "发布节奏：每 " + r.CadenceDays.ToString(CultureInfo.InvariantCulture) + " 天";
                if (!string.IsNullOrEmpty(r.ReleaseDate)) s += " · 最新发布 " + r.ReleaseDate;
                if (_updHasNextDate)
                {
                    int days = (int)Math.Ceiling((_updNextDateParsed.Date - DateTime.Today).TotalDays);
                    s += " · 下次计划 " + r.NextReleaseDate + (days > 0 ? "（剩 " + days.ToString(CultureInfo.InvariantCulture) + " 天）" : (days == 0 ? "（就是今天）" : "（已超期 " + Math.Abs(days).ToString(CultureInfo.InvariantCulture) + " 天）"));
                }
                else if (!string.IsNullOrEmpty(r.NextReleaseDate)) s += " · 下次计划 " + r.NextReleaseDate;
                List<string> inst = ReleaseManager.ListInstalled();
                s += " · 版本库已安装：" + (inst.Count > 0 ? JoinVersions(inst) : "暂无");
                lblUpdInfo.Text = s;
            }
            catch (Exception) { }
        }
        void RefreshInstalledCombo(string selectVer)
        {
            try
            {
                List<string> vers = ReleaseManager.ListInstalled();
                string want = selectVer ?? "";
                if (want.Length > 0) want = "v" + ReleaseManager.NormalizeVer(want);
                if (want.Length == 0 && cboInstalled.SelectedItem != null) want = Convert.ToString(cboInstalled.SelectedItem, CultureInfo.InvariantCulture);
                if (want.Length == 0 && vers.Contains(AppConfig.Version)) want = "v" + AppConfig.Version;
                if (want.Length == 0 && _updResult != null && _updResult.Ok && vers.Contains(_updResult.Latest)) want = "v" + _updResult.Latest;
                cboInstalled.BeginUpdate();
                cboInstalled.Items.Clear();
                if (vers.Count == 0)
                {
                    cboInstalled.Items.Add("（暂无版本）");
                    cboInstalled.SelectedIndex = 0;
                    cboInstalled.EndUpdate();
                    cboInstalled.Enabled = true;   // 保持启用（深色主题下拉框在禁用状态下会变成浅灰白底，破坏观感）；点击「切换并重启」会提示先安装
                    return;
                }
                foreach (string v in vers) cboInstalled.Items.Add("v" + v);
                int idx = cboInstalled.Items.IndexOf(want);
                if (idx < 0 && cboInstalled.Items.Count > 0) idx = 0;
                if (idx >= 0) cboInstalled.SelectedIndex = idx;
                cboInstalled.EndUpdate();
                cboInstalled.Enabled = true;
            }
            catch (Exception) { }
        }
        string JoinVersions(List<string> vers)
        {
            StringBuilder sb = new StringBuilder();
            int n = 0;
            for (int i = 0; i < vers.Count && n < 6; i++) { if (n > 0) sb.Append("、"); sb.Append("v" + vers[i]); n++; }
            if (vers.Count > n) sb.Append(" 等 " + vers.Count.ToString(CultureInfo.InvariantCulture) + " 个");
            return sb.ToString();
        }
        static string Truncate(string s, int max)
        {
            if (s == null) return "";
            if (max <= 1 || s.Length <= max) return s;
            return s.Substring(0, max - 1) + "…";
        }
        void OnUpdateInstallClick()
        {
            if (_updBusy) return;
            ReleaseManager.CheckResult r = _updResult;
            if (r == null || !r.Ok || !r.HasUpdate) { CheckUpdatesAsync(true); return; }
            if (ReleaseManager.IsInstalled(r.Latest)) { SwitchAndRestart(r.Latest); return; }
            _updBusy = true;
            try { btnUpdInstall.Enabled = false; btnCheckUpd.Enabled = false; } catch (Exception) { }
            SetUpdStatus(CWarn, "正在下载、校验并安装 v" + r.Latest + "…");
            Log("开始安装 v" + r.Latest + "（强制校验大小与 SHA-256 → 版本库临时目录组装 → 原子落位到 " + Path.Combine(ReleaseManager.VersionsDir, "v" + r.Latest) + "）…");
            ThreadPool.QueueUserWorkItem(delegate
            {
                string err = ""; string exe = "";
                try { exe = ReleaseManager.Install(r); }
                catch (Exception ex) { err = ex.Message; }
                try
                {
                    BeginInvoke((MethodInvoker)delegate
                    {
                        _updBusy = false;
                        try { btnCheckUpd.Enabled = true; } catch (Exception) { }
                        if (err.Length > 0)
                        {
                            SetUpdStatus(CErr, "安装失败：" + Truncate(err, 32));
                            Log("下载并安装更新失败：" + err);
                            try { RefreshUpdateUi(); } catch (Exception) { }
                            try { btnCheckUpd.Enabled = true; } catch (Exception) { }
                            MessageBox.Show(this, "下载并安装更新失败：\n\n" + err + "\n\n当前版本 v" + AppConfig.Version + " 未受影响，可稍后重试。", "版本与更新", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                            return;
                        }
                        Log("新版本 v" + r.Latest + " 已安装到本地版本库：" + exe);
                        RefreshUpdateUi();
                        RefreshInstalledCombo(r.Latest);
                        DialogResult dr = MessageBox.Show(this, "新版本 v" + r.Latest + " 已通过大小与 SHA-256 校验并原子安装到本地版本库：\n" + exe + "\n\n是否立即切换并重启到 v" + r.Latest + "？\n（当前正在运行的 v" + AppConfig.Version + " 不会被修改，之后可在「版本库」下拉里随时切回）", "版本与更新", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
                        if (dr == DialogResult.Yes) SwitchAndRestart(r.Latest);
                    });
                }
                catch (Exception) { _updBusy = false; }
            });
        }
        void OnSwitchClick()
        {
            string sel = cboInstalled.SelectedItem != null ? Convert.ToString(cboInstalled.SelectedItem, CultureInfo.InvariantCulture) : "";
            if (sel.Length == 0 || sel.StartsWith("（") || !ReleaseManager.IsVersionLike(sel.TrimStart('v', 'V')))
            {
                MessageBox.Show(this, "本地版本库还没有已安装的版本。\n先点「检查更新」→「下载并安装更新」，安装后的版本会出现在下拉列表里。", "版本与更新", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }
            SwitchAndRestart(sel);
        }
        void SwitchAndRestart(string ver)
        {
            string v = ReleaseManager.NormalizeVer(ver);
            if (v.Length == 0) return;
            if (ReleaseManager.CompareVersions(v, AppConfig.Version) == 0)
            {
                Log("当前已在运行 v" + v + "，无需切换");
                MessageBox.Show(this, "当前已经在运行 v" + v + "，无需切换。", "版本与更新", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }
            string exe = ReleaseManager.InstalledExePath(v);
            if (!ReleaseManager.IsInstalled(v))
            {
                MessageBox.Show(this, "本地版本库里的 v" + v + " 不完整或校验不一致：\n" + exe + "\n\n请点「检查更新」→「下载并安装更新」重新安装。", "版本与更新", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            if (MessageBox.Show(this, "将退出当前" + AppConfig.ChannelLabel + " v" + AppConfig.Version + "，并在旧进程完全退出后自动启动本地版本库中的 v" + v + "。\n\n新版本会重新拉起本机计算服务（127.0.0.1:" + AppConfig.Port + "），并自动打开桌面工作台窗口。\n\n确定切换吗？", "切换并重启", MessageBoxButtons.OKCancel, MessageBoxIcon.Question) != DialogResult.OK) return;
            try
            {
                ReleaseManager.ScheduleLaunch(exe, "--open", 20);
                Log("正在切换到本地版本 v" + v + " 并重启（等待旧进程退出后启动）：" + exe);
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "安排新版本启动失败：" + ex.Message, "版本与更新", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            ExitApp();
        }
        void OpenVersionsDir()
        {
            try
            {
                string dir = ReleaseManager.VersionsDir;
                if (!Directory.Exists(dir)) Directory.CreateDirectory(dir);
                ProcessStartInfo psi = new ProcessStartInfo("explorer.exe", "\"" + dir + "\"");
                psi.UseShellExecute = true;
                Process.Start(psi);
                Log("已打开本地版本库：" + dir);
            }
            catch (Exception ex) { Log("打开版本库失败：" + ex.Message); }
        }

        // ---------------- 内测版 → 发布版 同步（调用 scripts\promote.ps1） ----------------
        void OnPromoteClick()
        {
            if (_promoteBusy) return;
            string studio = Backend.FindStudioDir();
            string script = studio.Length > 0 ? Path.Combine(studio, @"scripts\promote.ps1") : "";
            if (script.Length == 0 || !File.Exists(script))
            {
                MessageBox.Show(this, "找不到同步脚本：\n" + (script.Length > 0 ? script : "scripts\\promote.ps1") + "\n\n请确认当前是内测版工作区（D:\\Design_center\\ParallelIKStudio）。", "同步到发布版", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            string betaVer = AppConfig.Version;
            DialogResult dr = MessageBox.Show(this,
                "将先运行自动化测试，再把当前内测版 v" + betaVer + " 打包同步为发布版，并更新冻结发布目录与「发布版」桌面快捷方式。\n\n· 当前内测版不会被关闭\n· 发布版若正在运行会先安全退出再更新\n· 同步完成后发布版端口为 127.0.0.1:8760，内测版保持 127.0.0.1:8761\n\n确定同步到发布版吗？",
                "同步内测版到发布版", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
            if (dr != DialogResult.Yes) return;
            _promoteBusy = true;
            try { if (btnPromote != null) btnPromote.Enabled = false; } catch (Exception) { }
            Log("开始同步内测版 v" + betaVer + " 到发布版（scripts\\promote.ps1）…");
            ThreadPool.QueueUserWorkItem(delegate
            {
                int exitCode = -1;
                string errText = "";
                StringBuilder tail = new StringBuilder();
                try
                {
                    ProcessStartInfo psi = new ProcessStartInfo("powershell.exe", "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\"");
                    psi.UseShellExecute = false;
                    psi.CreateNoWindow = true;
                    psi.RedirectStandardOutput = true;
                    psi.RedirectStandardError = true;
                    psi.WorkingDirectory = studio;
                    try { psi.StandardOutputEncoding = Encoding.UTF8; psi.StandardErrorEncoding = Encoding.UTF8; } catch (Exception) { }
                    Process p = new Process();
                    p.StartInfo = psi;
                    p.OutputDataReceived += delegate(object s, DataReceivedEventArgs de)
                    {
                        if (de.Data == null) return;
                        string line = de.Data.Trim();
                        if (line.Length == 0) return;
                        lock (tail) { tail.AppendLine(line); if (tail.Length > 6000) tail.Remove(0, tail.Length - 4000); }
                        LogFromAnyThread("[同步] " + line);
                    };
                    p.ErrorDataReceived += delegate(object s, DataReceivedEventArgs de)
                    {
                        if (de.Data == null) return;
                        string line = de.Data.Trim();
                        if (line.Length == 0) return;
                        lock (tail) { tail.AppendLine(line); if (tail.Length > 6000) tail.Remove(0, tail.Length - 4000); }
                        LogFromAnyThread("[同步错误] " + line);
                    };
                    p.Start();
                    p.BeginOutputReadLine();
                    p.BeginErrorReadLine();
                    p.WaitForExit();
                    exitCode = p.ExitCode;
                    p.Dispose();
                }
                catch (Exception ex) { errText = ex.Message; }
                string tailText = "";
                lock (tail) { tailText = tail.ToString(); }
                try
                {
                    BeginInvoke((MethodInvoker)delegate
                    {
                        _promoteBusy = false;
                        try { if (btnPromote != null) btnPromote.Enabled = true; } catch (Exception) { }
                        if (exitCode == 0)
                        {
                            Log("同步到发布版完成（exit=0）。");
                            string stableDir = Path.Combine(Path.GetDirectoryName(studio), "ParallelIKStudio-Release");
                            string stableExe = Path.Combine(stableDir, "ParallelIK-Studio.exe");
                            string ask = "内测版 v" + betaVer + " 已同步到发布版。\n\n发布版运行区：" + stableDir + "\n发布版 exe：" + stableExe + "\n\n是否现在启动发布版？（若发布版已在运行会自动切到新版）";
                            if (File.Exists(stableExe) && MessageBox.Show(this, ask, "同步到发布版", MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
                            {
                                try
                                {
                                    ProcessStartInfo lpsi = new ProcessStartInfo(stableExe, "--open");
                                    lpsi.UseShellExecute = true;
                                    lpsi.WorkingDirectory = stableDir;
                                    Process.Start(lpsi);
                                    Log("已启动发布版：" + stableExe);
                                }
                                catch (Exception ex) { Log("启动发布版失败：" + ex.Message); }
                            }
                        }
                        else
                        {
                            string msg = errText.Length > 0 ? errText : ("退出码 " + exitCode);
                            Log("同步到发布版失败：" + msg);
                            MessageBox.Show(this, "同步到发布版失败：\n\n" + msg + "\n\n最后输出：\n" + Truncate(tailText, 900), "同步到发布版", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                        }
                    });
                }
                catch (Exception) { _promoteBusy = false; }
            });
        }

        void SetupTray()
        {
            notifyIcon = new NotifyIcon();
            try { notifyIcon.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch (Exception) { notifyIcon.Icon = SystemIcons.Application; }
            notifyIcon.Text = "ParallelIK Studio " + AppConfig.ChannelLabel + " 桌面端";
            notifyIcon.Visible = true;
            ContextMenuStrip menu = new ContextMenuStrip();
            ToolStripMenuItem miOpenApp = new ToolStripMenuItem("打开 ParallelIK Studio 桌面工作台");
            miOpenApp.Click += delegate { OpenStudioApp(); };
            menu.Items.Add(miOpenApp);
            ToolStripMenuItem miShow = new ToolStripMenuItem("显示主面板");
            miShow.Click += delegate { ShowFromTray(); };
            menu.Items.Add(miShow);
            ToolStripMenuItem miRestart = new ToolStripMenuItem("重启本机计算服务");
            miRestart.Click += delegate { RestartBackend(); };
            menu.Items.Add(miRestart);
            menu.Items.Add(new ToolStripSeparator());
            ToolStripMenuItem miExit = new ToolStripMenuItem("退出（停止本机计算服务）");
            miExit.Click += delegate { ExitApp(); };
            menu.Items.Add(miExit);
            notifyIcon.ContextMenuStrip = menu;
            notifyIcon.DoubleClick += delegate { OpenStudioApp(); };
        }

        void ShowFromTray() { try { ShowInTaskbar = true; } catch (Exception) { } Show(); WindowState = FormWindowState.Normal; Activate(); }
        void ExitApp()
        {
            _exiting = true;
            try { notifyIcon.Visible = false; } catch (Exception) { }
            Close();
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (!_exiting && e.CloseReason == CloseReason.UserClosing)
            {
                e.Cancel = true;
                Hide();
                if (!_trayHintShown)
                {
                    _trayHintShown = true;
                    try { notifyIcon.ShowBalloonTip(2200, "ParallelIK Studio 桌面端", "已最小化到系统托盘，仍在后台守护本机计算服务。双击托盘图标打开桌面工作台，右键可退出。", ToolTipIcon.Info); } catch (Exception) { }
                }
                return;
            }
            base.OnFormClosing(e);
        }
        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            _exiting = true;
            try { timer.Stop(); } catch (Exception) { }
            try { Backend.StopIfOwned(); } catch (Exception) { }
            try { notifyIcon.Visible = false; notifyIcon.Dispose(); } catch (Exception) { }
            try { StudioLog.Write("==== ParallelIK Studio 退出 ===="); } catch (Exception) { }
            base.OnFormClosed(e);
        }

        protected override void OnShown(EventArgs e)
        {
            base.OnShown(e);
            if (_startMin) { try { _trayHintShown = true; ShowInTaskbar = false; Hide(); } catch (Exception) { } }
            Log("ParallelIK Studio 桌面端已启动（" + AppConfig.ChannelLabel + " v" + AppConfig.Version + " · 本地桌面软件模式 · 端口 " + AppConfig.Port + "）" + (_startMin ? "（--minimized 托盘模式）" : ""));
            try { StudioLog.Write("==== ParallelIK Studio " + AppConfig.ChannelLabel + " v" + AppConfig.Version + " 启动 pid=" + Process.GetCurrentProcess().Id.ToString(CultureInfo.InvariantCulture) + " args=[" + string.Join(" ", Environment.GetCommandLineArgs()) + "] ===="); } catch (Exception) { }
            StartHealthCheck();
            _updLastAutoUtc = DateTime.UtcNow;
            _updInfoDay = DateTime.Today;
            RefreshInstalledCombo("");
            CheckUpdatesAsync(false);
            ThreadPool.QueueUserWorkItem(delegate
            {
                bool ok = Backend.EnsureRunning(LogFromAnyThread);
                if (_startOpen && ok)
                {
                    try { BeginInvoke((MethodInvoker)delegate { OpenStudioApp(); }); } catch (Exception) { }
                }
            });
        }

        // ---------------- 本地入口（应用窗口）----------------
        static string FindAppBrowser()
        {
            string[] cands = new string[]
            {
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), @"Microsoft\Edge\Application\msedge.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Microsoft\Edge\Application\msedge.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Google\Chrome\Application\chrome.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Google\Chrome\Application\chrome.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), @"Google\Chrome\Application\chrome.exe")
            };
            foreach (string c in cands) { try { if (File.Exists(c)) return c; } catch (Exception) { } }
            return "";
        }
        // 用 Edge/Chrome 的 --app 模式打开独立应用窗口（无地址栏/标签页，独立 user-data-dir），
        // 并带上 --disable-background-timer-throttling 等参数，保证窗口失焦/最小化时页面定时器不被降频（拖动更顺）。
        void LaunchAppWindow()
        {
            string url = AppConfig.IsBeta ? (AppConfig.LocalWebUrl + "?channel=beta") : AppConfig.LocalWebUrl;
            string exe = FindAppBrowser();
            if (exe.Length == 0)
            {
                Log("未找到 Microsoft Edge 或 Google Chrome，无法启动桌面工作台应用窗口");
                MessageBox.Show(this, "未找到 Microsoft Edge 或 Google Chrome，无法启动桌面工作台应用窗口。\n\n本软件仅支持本地桌面软件模式（Edge / Chrome --app 独立窗口），请安装 Edge 或 Chrome 后重试。", "ParallelIK Studio 桌面端", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            try
            {
                string profile = AppConfig.WindowProfileDir;
                ProcessStartInfo psi = new ProcessStartInfo();
                psi.FileName = exe;
                psi.Arguments = "--app=\"" + url + "\" --user-data-dir=\"" + profile + "\" --window-size=1480,940 --window-position=140,60 --no-first-run --no-default-browser-check" +
                                " --disable-features=Translate,msEdgeSplitScreen --disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows";
                // 应用窗口 Profile 卫生：把上次被强杀的 Crashed 标记改回正常退出，避免 Edge 弹“恢复页面/恢复窗口”
                ProcUtil.SanitizeAppProfile(profile);
                psi.UseShellExecute = true;   // 走 ShellExecute：子进程不继承本进程句柄
                Process.Start(psi);
                _appOpenedAt = DateTime.Now;
                Log("已打开桌面工作台（本地应用窗口）：" + url);
                // 兜底：窗口若以最小化姿态出现（Edge 偶尔如此），1 秒后自动还原并置于前台
                ThreadPool.QueueUserWorkItem(delegate { try { ProcUtil.EnsureAppWindowFront(5000); } catch (Exception) { } });
            }
            catch (Exception ex)
            {
                Log("启动桌面工作台失败：" + ex.Message);
                MessageBox.Show(this, "启动桌面工作台失败：" + ex.Message, "ParallelIK Studio 桌面端", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }
        // 主按钮：打开 ParallelIK Studio 桌面工作台。若后端未就绪先拉起（后台线程），就绪后打开。
        int _openBusy = 0;
        void OpenStudioApp()
        {
            if (IsDisposed) return;
            if (Backend.Online) { LaunchAppWindow(); return; }
            if (Interlocked.CompareExchange(ref _openBusy, 1, 0) != 0) return;
            Log("本机计算服务尚未就绪，正在启动后打开桌面工作台…");
            ThreadPool.QueueUserWorkItem(delegate
            {
                bool ok = Backend.EnsureRunning(LogFromAnyThread);
                try
                {
                    BeginInvoke((MethodInvoker)delegate
                    {
                        Interlocked.Exchange(ref _openBusy, 0);
                        if (ok) LaunchAppWindow();
                        else MessageBox.Show(this, "本机计算服务尚未就绪。\n请确认 ParallelIKStudio 目录有效（.venv 与 par_ik），或点「重启」，稍后再点「打开 ParallelIK Studio 桌面工作台」。", "ParallelIK Studio 桌面端", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    });
                }
                catch (Exception) { Interlocked.Exchange(ref _openBusy, 0); }
            });
        }
        void BringAppWindowFront()
        {
            Log("正在查找并置前桌面工作台窗口…");
            ThreadPool.QueueUserWorkItem(delegate
            {
                bool ok = ProcUtil.EnsureAppWindowFront(1500);
                if (ok) LogFromAnyThread("已置前桌面工作台窗口");
                else LogFromAnyThread("未找到已打开的桌面工作台窗口，请点「▶ 打开 ParallelIK Studio 桌面工作台」");
            });
        }
        // 第二实例（再次双击软件/快捷方式）→ 本事件唤醒：显示主面板并打开桌面工作台
        void WakeLoop()
        {
            while (!_exiting)
            {
                try
                {
                    if (_wakeEvent != null && _wakeEvent.WaitOne(800))
                    {
                        if (_exiting) break;
                        try { BeginInvoke((MethodInvoker)delegate { ShowFromTray(); OpenStudioApp(); }); } catch (Exception) { }
                    }
                }
                catch (Exception) { Thread.Sleep(500); }
            }
        }
        void RestartBackend()
        {
            btnRestart.Enabled = false;
            Log("正在重启本机计算服务…");
            Backend.StopIfOwned();
            ThreadPool.QueueUserWorkItem(delegate
            {
                Thread.Sleep(400);
                Backend.EnsureRunning(LogFromAnyThread);
                CheckHealthNow();
                try { BeginInvoke((MethodInvoker)delegate { btnRestart.Enabled = true; }); } catch (Exception) { }
            });
        }
        void PickStudioDir()
        {
            using (FolderBrowserDialog dlg = new FolderBrowserDialog())
            {
                dlg.Description = "选择 ParallelIKStudio 目录（里面应有 .venv 与 par_ik 文件夹）";
                string cur = Backend.FindStudioDir();
                if (cur.Length > 0) dlg.SelectedPath = cur;
                if (dlg.ShowDialog(this) == DialogResult.OK)
                {
                    string d = dlg.SelectedPath;
                    if (!File.Exists(Path.Combine(d, @".venv\Scripts\python.exe")) || !Directory.Exists(Path.Combine(d, "par_ik")))
                    {
                        MessageBox.Show(this, "该目录缺少 .venv\\Scripts\\python.exe 或 par_ik\\，不是有效的 ParallelIKStudio 目录。", "ParallelIK Studio 桌面端", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                        return;
                    }
                    AppConfig.StudioDir = d;
                    AppConfig.Save();
                    Log("计算服务目录已设置为：" + d);
                    RestartBackend();
                }
            }
        }

        // ---------------- 日志 / 健康检查 / 定时刷新 ----------------
        void Log(string msg)
        {
            string line = DateTime.Now.ToString("HH:mm:ss", CultureInfo.InvariantCulture) + "  " + msg;
            try
            {
                if (txtLog.Lines.Length > 300)
                {
                    List<string> ls = new List<string>(txtLog.Lines);
                    ls.RemoveRange(0, ls.Count - 200);
                    txtLog.Lines = ls.ToArray();
                }
                txtLog.AppendText(line + Environment.NewLine);
            }
            catch (Exception) { }
            try { StudioLog.Write(msg); } catch (Exception) { }
        }
        void LogFromAnyThread(string msg)
        {
            try
            {
                if (IsDisposed) return;
                if (InvokeRequired) BeginInvoke((MethodInvoker)delegate { Log(msg); });
                else Log(msg);
            }
            catch (Exception) { }
        }
        void StartHealthCheck()
        {
            if (DateTime.UtcNow - _lastCheck < TimeSpan.FromMilliseconds(1200)) return;
            if (Interlocked.CompareExchange(ref _checking, 1, 0) != 0) return;
            _lastCheck = DateTime.UtcNow;
            ThreadPool.QueueUserWorkItem(delegate
            {
                try { Backend.CheckHealth(); }
                finally { Interlocked.Exchange(ref _checking, 0); }
            });
        }
        void CheckHealthNow()
        {
            Backend.CheckHealth();
        }
        void OnTick()
        {
            StartHealthCheck();
            // 后端状态
            if (Backend.Online)
            {
                lblDotSvc.ForeColor = COk;
                lblSvcState.ForeColor = COk;
                lblSvcState.Text = "在线 · v" + Backend.Version + " · " + Backend.LatencyMs.ToString(CultureInfo.InvariantCulture) + " ms";
            }
            else if (Backend.Starting)
            {
                lblDotSvc.ForeColor = CWarn; lblSvcState.ForeColor = CWarn; lblSvcState.Text = "正在启动…";
            }
            else
            {
                lblDotSvc.ForeColor = CErr; lblSvcState.ForeColor = CErr; lblSvcState.Text = "离线（自动重启中…）";
            }
            string dir = Backend.FindStudioDir();
            lblSvcDetail.Text = "计算服务目录：" + (dir.Length > 0 ? dir : "未找到（点右侧「更改目录…」选择 ParallelIKStudio）");
            // 后端自动守护：离线且不在启动中 → 自动重启（前 3 次间隔 8 s，之后 30 s，防止死循环）
            if (!Backend.Online && !Backend.Starting && !Backend.Ensuring && dir.Length > 0 && !_exiting)
            {
                double need = _autoRestartCount < 3 ? 8 : 30;
                if ((DateTime.UtcNow - _lastAutoRestartUtc).TotalSeconds >= need)
                {
                    _lastAutoRestartUtc = DateTime.UtcNow;
                    _autoRestartCount++;
                    Log("检测到本机计算服务离线，自动重启（第 " + _autoRestartCount.ToString(CultureInfo.InvariantCulture) + " 次）…");
                    ThreadPool.QueueUserWorkItem(delegate { Backend.EnsureRunning(LogFromAnyThread); });
                }
            }
            else if (Backend.Online && _autoRestartCount > 0 && (DateTime.UtcNow - _lastAutoRestartUtc).TotalSeconds > 60)
            {
                _autoRestartCount = 0;
            }
            // 系统信息
            double mt, ma; SysInfo.MemoryGb(out mt, out ma);
            lblSys.Text = _cpuText + " · 内存：" + JsonUtil.Format(mt, 1) + " GB（可用 " + JsonUtil.Format(ma, 1) + " GB） · 本机服务响应 " + (Backend.Online ? Backend.LatencyMs.ToString(CultureInfo.InvariantCulture) + " ms" : "—") + " · 仅监听 127.0.0.1:" + AppConfig.Port;
            // 桌面工作台
            if (_appOpenedAt != DateTime.MinValue)
            {
                lblDotApp.ForeColor = COk;
                lblAppState.ForeColor = COk;
                lblAppState.Text = "已打开 · " + _appOpenedAt.ToString("HH:mm:ss", CultureInfo.InvariantCulture) + " 启动（可点右侧「置前 / 还原」）";
            }
            else
            {
                lblDotApp.ForeColor = CSub;
                lblAppState.ForeColor = CSub;
                lblAppState.Text = "未打开 · 点下方按钮启动桌面工作台";
            }
            // 头部徽标 + 托盘提示
            if (Backend.Online)
            {
                lblHeadBadge.ForeColor = COk; lblHeadBadge.Text = "● 本机服务在线"; notifyIcon.Text = TruncateTip("ParallelIK Studio · 本机服务在线");
            }
            else if (Backend.Starting)
            {
                lblHeadBadge.ForeColor = CWarn; lblHeadBadge.Text = "● 本机服务启动中"; notifyIcon.Text = TruncateTip("ParallelIK Studio · 启动中");
            }
            else
            {
                lblHeadBadge.ForeColor = CErr; lblHeadBadge.Text = "● 本机服务离线"; notifyIcon.Text = TruncateTip("ParallelIK Studio · 离线");
            }
            // 版本与更新：每 30 分钟后台自动检查一次；跨天刷新“下次发布剩余天数”
            if (!_updBusy && !_exiting && (DateTime.UtcNow - _updLastAutoUtc).TotalSeconds >= 1800)
            {
                _updLastAutoUtc = DateTime.UtcNow;
                CheckUpdatesAsync(false);
            }
            if (_updInfoDay != DateTime.Today) { _updInfoDay = DateTime.Today; UpdateUpdInfoLine(); }
        }
        string TruncateTip(string s) { return s.Length > 63 ? s.Substring(0, 60) + "…" : s; }
    }

    static class Program
    {
        [STAThread]
        static void Main(string[] args)
        {
            bool startMin = false, startOpen = false;
            if (args != null)
            {
                foreach (string a in args)
                {
                    string la = (a ?? "").ToLowerInvariant();
                    if (la == "--minimized" || la == "-min" || la == "/min") startMin = true;
                    else if (la == "--open" || la == "-open") startOpen = true;
                }
            }
            bool created;
            using (Mutex mutex = new Mutex(true, AppConfig.IsBeta ? "ParallelIKStudioDesktop_Beta_SingleInstance" : "ParallelIKStudioDesktop_SingleInstance", out created))
            {
                if (!created)
                {
                    // 已有本通道实例在运行：唤醒它（显示主面板 + 打开桌面工作台），本进程直接退出
                    try
                    {
                        using (EventWaitHandle ev = EventWaitHandle.OpenExisting(AppConfig.IsBeta ? "ParallelIKStudio_Beta_ShowMain" : "ParallelIKStudio_ShowMain")) { ev.Set(); }
                    }
                    catch (Exception) { }
                    return;
                }
                try
                {
                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);
                    Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
                    Application.ThreadException += delegate(object s, ThreadExceptionEventArgs e) { try { StudioLog.Write("[UI异常] " + e.Exception); } catch (Exception) { } };
                    AppDomain.CurrentDomain.UnhandledException += delegate(object s, UnhandledExceptionEventArgs e) { try { StudioLog.Write("[未处理异常] " + e.ExceptionObject); } catch (Exception) { } };
                    ThreadPool.SetMinThreads(16, 16);
                    try { ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12; } catch (Exception) { }
                    AppConfig.Load();
                    AppConfig.Save();         // 立即重写为 v2.2.0 精简配置：自动清除旧版网页模式键（webUrl / publicShare / port）
                    ProcUtil.KillOrphans();   // 清掉上次异常退出遗留的孤儿（旧应用窗口 / 旧版隧道保活进程 / v1 运行器）
                    Application.Run(new MainForm(startMin, startOpen));
                }
                finally
                {
                    try { mutex.ReleaseMutex(); } catch (Exception) { }
                }
            }
        }
    }
}