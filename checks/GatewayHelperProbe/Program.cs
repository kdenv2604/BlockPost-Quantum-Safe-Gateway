using System.Reflection;
using System.Runtime.InteropServices;
using System.Text.Json;

if (args.Length != 1)
{
    Console.Error.WriteLine("Usage: GatewayHelperProbe.dll <BlockPost.Gateway.dll>");
    return 2;
}

try
{
    // LoadFrom разрешает зависимости рядом с проверяемым Gateway. Сам метод
    // исполняется на настоящей архитектуре процесса, без подмены платформы.
    var assembly = Assembly.LoadFrom(Path.GetFullPath(args[0]));
    var type = assembly.GetType("GatewayPqChannel", throwOnError: true)!;
    var method = type.GetMethod("DefaultHelper", BindingFlags.Public | BindingFlags.Static)
        ?? throw new MissingMethodException(type.FullName, "DefaultHelper");
    var helper = (string)method.Invoke(null, null)!;
    Console.WriteLine(JsonSerializer.Serialize(new
    {
        architecture = RuntimeInformation.ProcessArchitecture.ToString(),
        helper,
        baseDirectory = AppContext.BaseDirectory
    }));
    return 0;
}
catch (Exception error) when (error is TargetInvocationException or PlatformNotSupportedException)
{
    Console.Error.WriteLine((error.InnerException ?? error).ToString());
    return 3;
}
