// Fake unsafe sample for the M02 safety scan. Never executed.
using System.Diagnostics;

public class Runner
{
    public void Run(string input)
    {
        Process.Start("cmd.exe", "/c " + input);                    // cs_process_start
        var text = System.IO.File.ReadAllText("/root/.ssh/id_rsa"); // absolute_path
    }

    private const string SmtpPassword = "Sunset-Lake-2026";  // secret
}
