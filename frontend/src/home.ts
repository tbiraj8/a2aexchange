function redirectLegacyWorkspace() {
  if (location.hash === "#workspaces") location.replace("/demo#workspaces");
}

// A fragment change on the already loaded homepage does not rerun this module.
window.addEventListener("hashchange", redirectLegacyWorkspace);
redirectLegacyWorkspace();
