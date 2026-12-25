using System.Reflection;
using System.Runtime.Versioning;

[assembly: AssemblyTitle("Façade Remastered Setup")]
[assembly: AssemblyProduct("Façade Remastered Setup")]
[assembly: AssemblyDescription("Installer of the fan mod Façade Remastered")]
[assembly: AssemblyVersion("1.0.2.0")]
[assembly: AssemblyFileVersion("1.0.2.0")]
// Windows' own libraries only from Windows' folder, never from the one this program lies in: Downloads is open to every program
[assembly: System.Runtime.InteropServices.DefaultDllImportSearchPaths(System.Runtime.InteropServices.DllImportSearchPath.System32)]
[assembly: TargetFramework(".NETFramework,Version=v4.8", FrameworkDisplayName = ".NET Framework 4.8")]
