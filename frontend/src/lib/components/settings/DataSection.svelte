<script lang="ts" module>
  import type { Restored } from "$lib/api-types";
  type Done = Restored & { withoutPassword: boolean };
  let lastRestore: Done | null = null;
</script>

<script lang="ts">
  import { act, errMsg, ignoreFailure } from "$lib/act";
  import { api } from "$lib/api";
  import type { BackupContents } from "$lib/api-types";
  import { app, refreshState } from "$lib/app.svelte";
  import { isAboutPassword, LOCKED, withPassword } from "$lib/backup-password";
  import { Alert, AlertDescription } from "$lib/components/ui/alert";
  import { Button } from "$lib/components/ui/button";
  import { ConfirmDialog } from "$lib/components/ui/confirm-dialog";
  import { Input } from "$lib/components/ui/input";
  import X from "@lucide/svelte/icons/x";
  import { toast } from "svelte-sonner";
  import PhoneBackupRow from "./PhoneBackupRow.svelte";

  const phone = $derived(app.state?.on_phone === true);

  let file = $state<File | null>(null);
  let inspected = $state<BackupContents | null>(null);
  let problem = $state("");
  let asking = $state(false);
  let restored = $state<Done | null>(lastRestore);
  $effect(() => { lastRestore = restored; });

  let chooser = $state<HTMLInputElement | null>(null);
  let finished = $state(false);
  const chosen = $derived(finished ? null : inspected);
  let password = $state("");
  let passwordProblem = $state("");
  let passwordField = $state<HTMLInputElement | null>(null);
  let withoutPassword = $state(false);
  const locked = $derived(inspected?.needs_password === true);

  function forgetFile() { finished = true; file = null; if (chooser) chooser.value = ""; }

  function ask(e: SubmitEvent) {
    e.preventDefault();
    passwordProblem = password ? "" : "Enter the password, or restore without it.";
    if (passwordProblem) { passwordField?.focus(); return; }
    withoutPassword = false; asking = true;
  }

  function backToThePage() {
    if (!passwordProblem) return finished ? chooser : null;
    passwordField?.scrollIntoView({ block: "center" });
    return passwordField;
  }

  function askWithout() { passwordProblem = ""; password = ""; withoutPassword = true; asking = true; }

  async function choose(f: File | null) {
    file = f; inspected = null; finished = false; problem = ""; password = ""; passwordProblem = "";
    if (!f) return;
    try {
      const r = await api<BackupContents>("/api/backup/inspect", { method: "POST", body: f, failed: "Couldn’t read that backup" });
      if (file === f) inspected = r;
    } catch (err) { if (file === f) problem = errMsg(err); }
  }

  const n = (k: number, word: string) => `${k.toLocaleString("en-US")} ${word}${k === 1 ? "" : "s"}`;
  const total = (c: Record<string, number>) => Object.values(c).reduce((a, b) => a + b, 0);
  const when = (t: string | null | undefined) => {
    const d = t ? new Date(t) : null;
    return d && !isNaN(d.getTime()) ? d.toLocaleString("en-US", { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" }) : "an unknown date";
  };
  const dbName = (s: string | null | undefined) => (s === "postgres" ? "Postgres" : s || "an unknown database");
  const summary = $derived(inspected ? `Backup from ${when(inspected.created)}${phone ? "" : ` (${dbName(inspected.source)})`}: ${n(total(inspected.counts), "row")}` : "");
  const tables = $derived(inspected
    ? [...new Set([...Object.keys(inspected.counts), ...Object.keys(inspected.current)])].sort()
      .map((t) => ({ name: t.replace(/_/g, " "), backup: inspected!.counts[t] ?? 0, here: inspected!.current[t] ?? 0 }))
      .filter((t) => t.backup || t.here)
    : []);
  const hasData = $derived(!!inspected && total(inspected.current) > 0);

  const lastBackup = $derived.by(() => {
    const d = app.state?.last_backup ? new Date(app.state.last_backup) : null;
    if (!d || isNaN(d.getTime())) return null;
    const year = d.getFullYear() !== new Date().getFullYear();
    return { day: d.toLocaleDateString("en-US", { month: "short", day: "numeric", ...(year ? { year: "numeric" } : {}) }), full: when(app.state!.last_backup) };
  });
  function downloaded() { setTimeout(() => { refreshState().catch(ignoreFailure); }, 3000); }

  async function restore() {
    const f = file;
    if (!f) return false;
    const wasLocked = locked, body = wasLocked && !withoutPassword ? withPassword(password, f) : f;
    const done = await act(async () => {
      restored = { ...await api<Restored>("/api/restore", { method: "POST", body, failed: "Restore failed" }), withoutPassword: wasLocked && withoutPassword };
      password = "";
      if (wasLocked || phone) forgetFile();
      toast.success("Restored");
      await refreshState();
    }, { onError: (message, err) => { if (isAboutPassword(err)) { passwordProblem = message; password = ""; } else toast.error(message); } });
    return done || finished || passwordProblem !== "";
  }
</script>

<section aria-labelledby="data-title" class="space-y-2">
  <h2 id="data-title" class="eyebrow px-1">Data</h2>
  <div class="rows">
    {#if phone}<PhoneBackupRow last={lastBackup?.day ?? null} />
    {:else}
      <div class="row">
        <div>
          <p class="font-medium">Back up everything</p>
          <p class="text-sm text-muted-foreground">
            {#if lastBackup}<span title={lastBackup.full}>Last backup {lastBackup.day}.</span>{:else}No backup downloaded yet.{/if}
            Your saved secrets are in it, encrypted. Keep the file private.
          </p>
        </div>
        <Button href="/api/backup" download onclick={downloaded}
          title={`Everything, from the Postgres database. Restoring it elsewhere needs this Waypoint’s secret key.`}>Download backup</Button>
      </div>
    {/if}
    <div class="row items-stretch">
      <div class="flex w-full flex-col gap-3">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <label class="flex min-w-0 flex-col gap-1.5 text-sm text-muted-foreground">
            <span class="font-medium text-foreground">Restore from a file</span>
            <input type="file" accept=".gz,.json,application/gzip,application/json" bind:this={chooser} onchange={(e) => choose(e.currentTarget.files?.[0] ?? null)}
              class="w-full max-w-72 cursor-pointer text-sm file:mr-3 file:cursor-pointer file:rounded-md file:border-0 file:bg-secondary file:px-3 file:py-2 file:text-sm file:font-medium file:text-secondary-foreground" />
          </label>
          {#if !chosen?.needs_password}<Button variant="outline" disabled={!chosen} onclick={() => (asking = true)}>Restore…</Button>{/if}
        </div>
        {#if chosen}
          <div class="rounded-lg bg-muted p-3 text-sm" data-testid="backup-summary">
            <p class="mb-2">{summary}.</p>
            {#if tables.length}
              <table class="w-full text-left">
                <thead><tr class="text-xs text-muted-foreground"><th class="pb-1 font-medium">Table</th><th class="pb-1 text-right font-medium">In the backup</th><th class="pb-1 text-right font-medium">Here now</th></tr></thead>
                <tbody>{#each tables as t (t.name)}<tr><td class="py-0.5">{t.name}</td><td class="py-0.5 text-right">{t.backup.toLocaleString("en-US")}</td><td class="py-0.5 text-right">{t.here.toLocaleString("en-US")}</td></tr>{/each}</tbody>
              </table>
            {/if}
          </div>
          {#if chosen.needs_password}
            <form class="flex flex-col gap-4" onsubmit={ask} data-testid="backup-password">
              <p id="password-locks" class="text-sm">Its {LOCKED} are locked with a password.</p>
              {#if passwordProblem}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{passwordProblem}</p>{/if}
              <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">The backup’s password</span>
                <Input bind:ref={passwordField} bind:value={password} type="password" name="password" autocomplete="current-password" autocapitalize="none" spellcheck={false}
                  aria-describedby="password-locks" aria-invalid={!!passwordProblem} /></label>
              <div class="flex flex-wrap gap-2">
                <Button type="submit">Restore…</Button>
                <Button type="button" variant="outline" onclick={askWithout}>Restore without the password…</Button>
              </div>
            </form>
          {/if}
        {:else if problem}<p class="text-sm text-signal-ink bg-signal-soft rounded-lg p-3" role="alert">{problem}</p>
        {:else if file}<p class="text-sm text-muted-foreground">Reading the backup…</p>{/if}
        {#if restored}
          <Alert class="pr-11">
            <AlertDescription class="flex flex-col gap-1.5 text-sm leading-relaxed">
              <p class="font-medium text-foreground">Restored the backup from {when(restored.created)}.</p>
              {#if restored.safety_copy && phone}<p>A copy of what was here before is kept on this iPhone.</p>
              {:else if restored.safety_copy}<p>A copy of what was here before is at <code class="code rounded bg-muted px-1 break-all normal-case tracking-normal">{restored.safety_copy}</code>.</p>{/if}
              {#if restored.withoutPassword}
                <p class="text-signal-ink">Its {LOCKED} can’t be read without its password. Restore it again with the password, or enter the numbers again on People.</p>
              {:else if restored.unreadable_secrets.length && phone}
                <p class="text-signal-ink">Its {LOCKED} can’t be read here, because only the Waypoint that made the backup has the key to them. Enter the numbers again on People.</p>
              {:else if restored.unreadable_secrets.length}
                <p class="text-signal-ink">{n(restored.unreadable_secrets.length, "saved secret")} can’t be read with this Waypoint’s secret key
                  (<span class="code normal-case tracking-normal">{restored.unreadable_secrets.join(", ")}</span>). Set the key the backup was made with as
                  <code class="code rounded bg-muted px-1 normal-case tracking-normal">WAYPOINT_SECRET_KEY_OLD</code> and restart, or enter them again.</p>
              {/if}
            </AlertDescription>
            <Button variant="ghost" size="icon" class="absolute top-1.5 right-1.5" aria-label="Dismiss" onclick={() => (restored = null)}><X /></Button>
          </Alert>
        {/if}
      </div>
    </div>
  </div>
</section>

<ConfirmDialog bind:open={asking} title="Replace everything with this backup?" confirmLabel="Restore" busyLabel="Restoring…" destructive
  typeToConfirm="RESTORE" returnFocus={backToThePage} onconfirm={restore}>
  {#snippet description()}
    <p>{summary}.</p>
    <p>This replaces everything {phone ? "on this iPhone" : "in this Waypoint"} (currently {n(total(inspected?.current ?? {}), "row")}) with the backup. It can’t be undone.</p>
    {#if locked && withoutPassword}<p>Without its password, its {LOCKED} can’t be read.</p>{/if}
    {#if hasData}<p>{phone ? "Waypoint first keeps a copy of what’s here now on this iPhone." : "Waypoint first saves a copy of what’s here now in its data folder."}</p>{/if}
  {/snippet}
</ConfirmDialog>
