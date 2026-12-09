const byId = id => document.getElementById(id);
const screens = document.querySelectorAll(".card > section");
const accountOptions = {
  persistSession: false,
  detectSessionInUrl: false,
};
const oauthPage = location.pathname === "/oauth/consent";
const authorizationId = oauthPage
  ? new URLSearchParams(location.search).get("authorization_id")
  : null;

let auth;
let createRecoveryAuth;
let recoveryAuth;
let email = "";
let codePurpose = "signup";
let resendAfter = 0;
let resendTimer;
let screen = "loading";
let busy = false;
let connection;
let account;
let localPostgresEnabled = false;

function feedback(text = "", kind = "notice") {
  for (const id of ["notice", "error"]) {
    byId(id).textContent = id === kind ? text : "";
    byId(id).hidden = !byId(id).textContent;
  }
}

function navigate(next, message = "") {
  screen = next;
  for (const section of screens) section.hidden = section.id !== next;
  const emailInput = byId(next + "-form")?.elements.email;
  if (emailInput) emailInput.value = email;
  byId("account").hidden = !account;
  byId("account-email").textContent = account?.email || "";
  byId(next).querySelector("h1")?.focus();
  feedback(message);
}

function updateResend() {
  const seconds = Math.max(0, Math.ceil((resendAfter - Date.now()) / 1000));
  byId("resend").disabled = busy || seconds > 0;
  byId("resend").textContent = seconds ? "Resend in " + seconds + "s" : "Resend code";
  if (!seconds) clearInterval(resendTimer);
}

function startResendCooldown() {
  resendAfter = Date.now() + 60_000;
  clearInterval(resendTimer);
  resendTimer = setInterval(updateResend, 1000);
  updateResend();
}

function authMessage(error, fallback) {
  if (error.code === "over_email_send_rate_limit") {
    return "The email sending limit has been reached. Wait before requesting another code.";
  }
  if (error.status === 429 || error.code?.includes("rate_limit")) {
    return "Too many attempts. Wait a moment and try again.";
  }
  const messages = {
    invalid_credentials: "The email or password is incorrect.",
    email_address_not_authorized: "This address cannot receive codes with the current email sender. Contact the site administrator.",
    email_address_invalid: "Use a valid email address that can receive messages.",
    email_not_confirmed: "Verify your email before signing in.",
    otp_expired: "That code is invalid or expired. Request a new code and try again.",
    weak_password: "Choose a stronger password and try again.",
    same_password: "Choose a password that differs from your current password.",
    signup_disabled: "New accounts are currently unavailable.",
    user_already_exists: "If you already have an account, sign in or reset your password.",
  };
  return messages[error.code] || fallback;
}

async function act(fn, fallback) {
  if (busy) return;
  busy = true;
  feedback("Working…");
  const controls = Array.from(document.querySelectorAll("button, input, select"))
    .filter(control => !control.disabled);
  controls.forEach(control => { control.disabled = true; });
  byId(screen).setAttribute("aria-busy", "true");
  const activeScreen = screen;
  try {
    await fn();
  } catch (error) {
    feedback(authMessage(error, fallback), "error");
  } finally {
    byId(activeScreen).removeAttribute("aria-busy");
    controls.forEach(control => { control.disabled = false; });
    busy = false;
    updateResend();
    if (byId("notice").textContent === "Working…") feedback();
  }
}

function onSubmit(id, operation, fallback) {
  byId(id + "-form").addEventListener("submit", event => {
    event.preventDefault();
    const form = event.currentTarget;
    // Read the fields before disabling them while the request is running.
    const fields = Object.fromEntries(new FormData(form));
    void act(() => operation(fields, form), fallback);
  });
}

function passwordsMatch(fields, form) {
  const confirmation = form.elements.confirmation;
  const error = byId(confirmation.getAttribute("aria-describedby"));
  if (fields.password === fields.confirmation) return true;
  confirmation.setAttribute("aria-invalid", "true");
  error.textContent = "Passwords must match.";
  error.hidden = false;
  queueMicrotask(() => confirmation.focus());
  return false;
}

function clearPasswordError(form) {
  const confirmation = form.elements.confirmation;
  confirmation.removeAttribute("aria-invalid");
  byId(confirmation.getAttribute("aria-describedby")).hidden = true;
}

function showCode(purpose, message, codeRequested = true) {
  codePurpose = purpose;
  byId("code-email").textContent = email;
  byId("verify-heading").textContent = purpose === "signup" ? "Verify your email" : "Verify reset code";
  byId("verify-submit").textContent = purpose === "signup" ? "Verify email" : "Verify code";
  byId("verify-form").reset();
  navigate("verify", message);
  if (codeRequested) startResendCooldown();
}

async function api(method, body) {
  const { data, error } = await auth.getSession();
  if (error) throw error;
  if (!data.session) {
    account = undefined;
    navigate("signin", "Your session ended. Sign in again to continue.");
    return null;
  }
  const response = await fetch("/api/connection", {
    method,
    headers: { Authorization: "Bearer " + data.session.access_token, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 401) {
    account = undefined;
    navigate("signin", "Sign in with a verified account to continue.");
    return null;
  }
  if (!response.ok) throw Error("Connection request failed");
  return response.json();
}

function updateConnectionTls() {
  const fields = byId("connection-form").elements;
  const local = localPostgresEnabled
    && ["localhost", "127.0.0.1"].includes(fields.host.value.trim().toLowerCase());
  byId("connection-tls").hidden = local;
  byId("local-tls-note").hidden = !local;
  fields.ssl_mode.disabled = local;
}

function showConnection(editing = false) {
  const form = byId("connection-form");
  form.reset();
  byId("connection-status").textContent = connection
    ? "Connected to " + connection.database_name + " at " + connection.host
    : "No database connected";
  byId("connection-actions").hidden = !connection || editing;
  byId("remove-confirmation").hidden = true;
  form.hidden = Boolean(connection) && !editing;
  byId("cancel-edit").hidden = !connection;
  byId("save-connection").textContent = connection ? "Save replacement" : "Save connection";
  if (connection && editing) {
    for (const name of ["host", "port", "database_name", "username"]) {
      form.elements[name].value = connection[name];
    }
    if (connection.ssl_mode !== "disable") form.elements.ssl_mode.value = connection.ssl_mode;
    form.elements.host.focus();
  }
  updateConnectionTls();
}

function returnToClient(redirect) {
  const target = new URL(redirect);
  if (!["https:", "http:"].includes(target.protocol)) throw Error("Invalid return address");
  history.replaceState(null, "", "/connect");
  location.assign(target.href);
}

async function showSignedIn() {
  const { data, error } = await auth.getUser();
  if (error) throw error;
  const user = data.user;
  if (!user?.email_confirmed_at || user.is_anonymous) {
    await auth.signOut({ scope: "local" });
    navigate("signin", "Verify your email to continue.");
    return;
  }
  account = user;
  if (oauthPage) {
    const { data: details, error: consentError } = await auth.oauth.getAuthorizationDetails(authorizationId);
    if (consentError || !details) {
      navigate("oauth-error");
      return;
    }
    if (!("authorization_id" in details)) {
      returnToClient(details.redirect_url);
      return;
    }
    byId("client-name").textContent = details.client?.name || details.client?.client_name || "MCP client";
    byId("client-scopes").textContent = details.scope || "No additional identity scopes";
    byId("client-redirect").textContent = details.redirect_uri || "Provided by the client";
    byId("consent-email").textContent = user.email;
    navigate("consent");
    return;
  }
  const metadata = await api("GET");
  if (!metadata) return;
  connection = metadata.connected ? metadata : undefined;
  showConnection();
  navigate("connection");
}

for (const button of document.querySelectorAll("[data-screen]")) {
  button.addEventListener("click", () => {
    const currentForm = byId(screen + "-form");
    email = currentForm?.elements.email?.value.trim() || email;
    currentForm?.reset();
    if (currentForm?.elements.confirmation) clearPasswordError(currentForm);
    navigate(button.dataset.screen);
  });
}

for (const id of ["signup", "reset"]) {
  const form = byId(id + "-form");
  form.addEventListener("input", () => clearPasswordError(form));
}

onSubmit("signin", async (fields, form) => {
  email = fields.email.trim();
  const { error } = await auth.signInWithPassword({ email, password: fields.password });
  form.elements.password.value = "";
  if (error?.code === "email_not_confirmed") {
    showCode("signup", "Enter your confirmation code or request a fresh one.", false);
    return;
  }
  if (error) throw error;
  await showSignedIn();
}, "Could not sign in or load your account. Please try again.");

onSubmit("signup", async (fields, form) => {
  if (!passwordsMatch(fields, form)) return;
  email = fields.email.trim();
  try {
    const { data, error } = await auth.signUp({ email, password: fields.password });
    if (error?.code === "user_already_exists") {
      showCode("signup", "If the address can be registered, a code will arrive shortly.");
      return;
    }
    if (error) throw error;
    if (data.session) {
      await auth.signOut({ scope: "local" });
      feedback("Email verification is unavailable. Contact the site administrator.", "error");
      return;
    }
    showCode("signup", "If the address can be registered, a code will arrive shortly.");
  } finally {
    form.elements.password.value = "";
    form.elements.confirmation.value = "";
  }
}, "Could not create your account. Please try again.");

async function sendRecoveryCode() {
  const { error } = await auth.resetPasswordForEmail(email);
  if (error && error.code !== "user_not_found") throw error;
}

onSubmit("forgot", async fields => {
  email = fields.email.trim();
  await sendRecoveryCode();
  showCode("recovery", "If the address has an account, a code will arrive shortly.");
}, "Could not request a reset code. If this continues, contact the site administrator.");

byId("resend").addEventListener("click", () => act(async () => {
  if (codePurpose === "recovery") {
    await sendRecoveryCode();
  } else {
    const { error } = await auth.resend({ type: "signup", email });
    if (error && !["user_not_found", "user_already_exists"].includes(error.code)) throw error;
  }
  startResendCooldown();
  feedback("If a code can be sent to this address, it will arrive shortly.");
}, "Could not request a new code. If this continues, contact the site administrator."));

byId("change-email").addEventListener("click", () => {
  navigate(codePurpose === "signup" ? "signup" : "forgot");
});

onSubmit("verify", async (fields, form) => {
  const recovery = codePurpose === "recovery";
  // Keep the recovery session separate from the app session and its database controls.
  const verifier = recovery ? createRecoveryAuth() : auth;
  const { data, error } = await verifier.verifyOtp({
    email, token: fields.code, type: recovery ? "recovery" : "signup",
  });
  form.reset();
  if (error) throw error;
  if (!data.session) throw Error("Missing verification session");
  if (recovery) {
    recoveryAuth = verifier;
    navigate("reset");
  } else {
    await showSignedIn();
  }
}, "That code could not be verified. Check it or request a new one.");

onSubmit("reset", async (fields, form) => {
  if (!passwordsMatch(fields, form)) return;
  try {
    const { error } = await recoveryAuth.updateUser({ password: fields.password });
    if (error?.code === "session_not_found" || error?.code === "session_expired") {
      recoveryAuth = undefined;
      navigate("forgot", "Your reset session expired. Request a new code.");
      return;
    }
    if (error) throw error;
    // The password is already updated. Discard this in-memory recovery client even
    // if Supabase cannot revoke its session immediately.
    await recoveryAuth.signOut({ scope: "local" }).catch(() => {});
    recoveryAuth = undefined;
    navigate("signin", "Password updated. Sign in with your new password.");
  } finally {
    form.reset();
  }
}, "Could not update your password. Please try again.");

for (const [id, method] of [["approve", "approveAuthorization"], ["deny", "denyAuthorization"]]) {
  byId(id).addEventListener("click", () => act(async () => {
    const { data, error } = await auth.oauth[method](authorizationId, { skipBrowserRedirect: true });
    if (error) {
      if (error.status === 400 || error.status === 404 || error.status === 410) {
        navigate("oauth-error");
        return;
      }
      throw error;
    }
    returnToClient(data.redirect_url);
  }, "Could not complete authorization. Please try again."));
}

byId("logout").addEventListener("click", () => act(async () => {
  const { error } = await auth.signOut({ scope: "local" });
  if (error) throw error;
  account = undefined;
  connection = undefined;
  navigate("signin", "Signed out.");
}, "Could not sign out. Please try again."));

byId("edit-connection").addEventListener("click", () => showConnection(true));
byId("connection-form").elements.host.addEventListener("input", updateConnectionTls);
byId("cancel-edit").addEventListener("click", () => {
  showConnection();
  byId("edit-connection").focus();
});
byId("ask-remove").addEventListener("click", () => {
  byId("remove-confirmation").hidden = false;
  byId("cancel-remove").focus();
});
byId("cancel-remove").addEventListener("click", () => {
  byId("remove-confirmation").hidden = true;
  byId("ask-remove").focus();
});
byId("remove-connection").addEventListener("click", () => act(async () => {
  if (!await api("DELETE")) return;
  connection = undefined;
  showConnection();
  feedback("Connection removed.");
}, "Could not remove the connection. Please try again."));

onSubmit("connection", async (fields, form) => {
  try {
    const saved = await api("PUT", { ...fields, host: fields.host.trim(), port: Number(fields.port) });
    if (!saved) return;
    connection = saved;
    showConnection();
    feedback("Connection saved.");
  } finally {
    form.elements.password.value = "";
  }
}, "Could not save the connection. Check the public host, database credentials, and TLS setting.");

try {
  const response = await fetch("/config");
  if (!response.ok) throw Error("Configuration unavailable");
  const config = await response.json();
  localPostgresEnabled = config.local_postgres_enabled === true;
  const { createClient } = await import("https://esm.sh/@supabase/supabase-js@2.89.0");
  auth = createClient(config.url, config.key, { auth: accountOptions }).auth;
  createRecoveryAuth = () => createClient(config.url, config.key, {
    auth: { ...accountOptions, storageKey: "secure-database-recovery", autoRefreshToken: false },
  }).auth;
  if (oauthPage && !authorizationId) {
    navigate("oauth-error");
  } else {
    if (authorizationId) {
      byId("signin-purpose").textContent = "Sign in to review this MCP client’s access request.";
    }
    navigate("signin");
  }
} catch {
  byId("loading").hidden = true;
  feedback("Secure Database could not load. Refresh the page to try again.", "error");
}
