// Окно входа на сайт для «Скачать»: отдельная программа рядом с Duplio, движок — Edge (WebView2), который уже есть в Windows.
//
// Что открыть, приходит строкой JSON на вход: {url, home, marks, title, hint, bg, text, data, near}. Вошёл — cookies страницы home
// уходят строкой JSON на выход, в канал к Duplio: на диск и в журнал здесь не пишется ничего. Режим InPrivate: сам движок их тоже
// не хранит. Пароль видит только страница сайта. Закрыли Duplio — вход закрывается, канал оборвался.
// Сборка — tools/fetch_tools.py (csc из .NET Framework, C# 5).
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

class Login : Form
{
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);

    readonly Dictionary<string, object> ask;
    readonly WebView2 view = new WebView2();
    readonly Label where = new Label(), hint = new Label();
    readonly System.Windows.Forms.Timer look = new System.Windows.Forms.Timer { Interval = 700 };
    readonly bool names;            // проверка без человека: только имена cookies, окно за экраном
    bool busy, gone;
    string answer = "{\"state\":\"closed\"}";

    string Str(string key) { object v; return ask.TryGetValue(key, out v) && v is string ? (string)v : ""; }

    Login(Dictionary<string, object> a, bool names)
    {
        ask = a;
        this.names = names;
        Text = Str("title");
        Font = new Font("Segoe UI", 10);
        BackColor = Color.FromArgb(unchecked((int)0xff000000) | Convert.ToInt32(Str("bg").TrimStart('#'), 16));
        ForeColor = Color.FromArgb(unchecked((int)0xff000000) | Convert.ToInt32(Str("text").TrimStart('#'), 16));
        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch (ArgumentException) { }
        var room = Screen.FromPoint(Cursor.Position).WorkingArea;
        int line = Font.Height;
        Size = new Size(Math.Min(room.Width, line * 48), Math.Min(room.Height, line * 44));
        StartPosition = FormStartPosition.Manual;
        Location = names ? new Point(-9000, 0) : new Point(room.X + (room.Width - Width) / 2, room.Y + (room.Height - Height) / 2);
        ShowInTaskbar = !names;
        // Адрес — сверху и крупно: человек вводит пароль и должен видеть, чья это страница.
        where.Dock = DockStyle.Top;
        where.Height = line * 2;
        where.TextAlign = ContentAlignment.MiddleLeft;
        where.Padding = new Padding(line / 2, 0, line / 2, 0);
        where.Font = new Font("Segoe UI", 11, FontStyle.Bold);
        where.UseMnemonic = hint.UseMnemonic = false;
        hint.Dock = DockStyle.Bottom;
        hint.Height = line * 3;
        hint.TextAlign = ContentAlignment.MiddleLeft;
        hint.Padding = new Padding(line / 2, 0, line / 2, 0);
        hint.Text = Str("hint");
        view.Dock = DockStyle.Fill;
        view.CreationProperties = new CoreWebView2CreationProperties { UserDataFolder = Str("data"), IsInPrivateModeEnabled = true };
        Controls.Add(view);
        Controls.Add(where);
        Controls.Add(hint);
        look.Tick += async (o, e) => await Look();
        Load += async (o, e) => await Start();
    }

    async Task Start()
    {
        try { await view.EnsureCoreWebView2Async(null); }
        catch (Exception e)          // движка нет или он не поднялся — причину скажет Duplio
        {
            answer = "{\"state\":\"engine\",\"why\":" + new JavaScriptSerializer().Serialize(e.GetType().Name) + "}";
            Close();
            return;
        }
        if (gone) return;
        var w = view.CoreWebView2;
        w.Settings.AreDevToolsEnabled = false;
        w.Settings.AreHostObjectsAllowed = false;
        w.Settings.IsWebMessageEnabled = false;
        w.Settings.IsPasswordAutosaveEnabled = false;
        w.Settings.IsGeneralAutofillEnabled = false;
        w.SourceChanged += (o, e) =>
        {
            Uri u;
            where.Text = Uri.TryCreate(w.Source, UriKind.Absolute, out u) ? u.Host : "";
        };
        w.NavigationStarting += (o, e) => e.Cancel = !Safe(e.Uri);
        w.NewWindowRequested += (o, e) => { e.Handled = true; if (Safe(e.Uri)) w.Navigate(e.Uri); };
        w.DownloadStarting += (o, e) => e.Cancel = true;
        w.PermissionRequested += (o, e) => e.State = CoreWebView2PermissionState.Deny;
        w.Navigate(Str("url"));
        SetForegroundWindow(Handle);
        look.Start();
    }

    static bool Safe(string uri) { return uri.StartsWith("https://", StringComparison.OrdinalIgnoreCase) || uri == "about:blank"; }

    /// Вошёл — это когда у сайта появились все cookies из marks. Берём ровно то, что браузер сам отдал бы странице home.
    async Task Look()
    {
        if (busy || gone) return;
        busy = true;
        try
        {
            var all = await view.CoreWebView2.CookieManager.GetCookiesAsync(Str("home"));
            if (gone) return;
            var marks = ((System.Collections.IEnumerable)ask["marks"]).Cast<object>().Select(x => x.ToString()).ToList();
            if (names)
            {
                answer = new JavaScriptSerializer().Serialize(new { state = "names", names = all.Select(c => c.Name).ToList() });
                return;
            }
            if (!marks.All(m => all.Any(c => c.Name == m && c.Value != ""))) return;
            var zero = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc);
            answer = new JavaScriptSerializer { MaxJsonLength = 8 << 20 }.Serialize(new
            {
                state = "ok",
                cookies = all.Select(c => new
                {
                    name = c.Name, value = c.Value, domain = c.Domain, path = c.Path, secure = c.IsSecure, http = c.IsHttpOnly,
                    until = c.IsSession ? 0L : (long)(c.Expires.ToUniversalTime() - zero).TotalSeconds
                }).ToList()
            });
            Close();
        }
        catch (InvalidOperationException) { }        // страница как раз закрывается
        catch (COMException) { }
        finally { busy = false; }
    }

    protected override void OnFormClosed(FormClosedEventArgs e)
    {
        gone = true;
        look.Stop();
        view.Dispose();
        base.OnFormClosed(e);
    }

    [STAThread]
    static int Main(string[] args)
    {
        SetProcessDPIAware();
        var input = new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false));
        string line = input.ReadLine();
        if (string.IsNullOrEmpty(line)) return 2;     // запустили не из Duplio
        var ask = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(line);
        Application.EnableVisualStyles();
        var form = new Login(ask, args.Length > 0 && args[0] == "--names");
        var watch = new Thread(() =>
        {
            try { while (input.ReadLine() != null) { } } catch (IOException) { }
            try { form.BeginInvoke(new Action(form.Close)); } catch (InvalidOperationException) { }
        });
        watch.IsBackground = true;
        form.HandleCreated += (o, e) => { if (!watch.IsAlive) watch.Start(); };
        Application.Run(form);
        using (var o = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false))) o.WriteLine(form.answer);
        return 0;
    }
}
