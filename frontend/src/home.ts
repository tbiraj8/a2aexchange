if (location.hash === "#workspaces") location.replace("/demo#workspaces");
const chart = document.querySelector("#chart")!;
for (let i = 0; i < 100; i++) chart.append(document.createElement("i"));
