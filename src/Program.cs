using Microsoft.AspNetCore.Components.WebAssembly.Hosting;
using MudBlazor.Services;
using ResultsPage;
using ResultsPage.Data;

var builder = WebAssemblyHostBuilder.CreateDefault(args);
builder.RootComponents.Add<App>("#app");

builder.Services.AddMudServices();
// BaseAddress follows <base href="./">, so results.json and showcase/ resolve next to index.html.
builder.Services.AddScoped(_ => new HttpClient { BaseAddress = new Uri(builder.HostEnvironment.BaseAddress) });
builder.Services.AddScoped<ResultsStore>();
builder.Services.AddScoped<UiState>();

var host = builder.Build();

// Take the colour choice index.html already applied, before the first render, so a dark reader never sees a light flash.
await host.Services.GetRequiredService<UiState>().InitThemeAsync();

await host.RunAsync();
