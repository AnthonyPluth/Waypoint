<script lang="ts" module>
  import type { NtfyDestination } from "$lib/api-types";

  export const NTFY_SH = "https://ntfy.sh";
  const TOPIC_LETTERS = "abcdefghijkmnpqrstuvwxyz23456789";

  export const randomTopic = (): string =>
    `waypoint-${Array.from(crypto.getRandomValues(new Uint8Array(20)), (n) => TOPIC_LETTERS[n % TOPIC_LETTERS.length]).join("")}`;

  const LAST_FAILED: Record<Exclude<NonNullable<NtfyDestination["problem"]>, "locked">, string> = {
    unreachable: "Waypoint couldn’t reach the ntfy server.",
    refused: "ntfy refused the access token or the topic.",
    limited: "ntfy said it was sent too many messages.",
    failed: "the server didn’t accept it.",
  };

  export const problemText = (problem: NonNullable<NtfyDestination["problem"]>): string =>
    problem === "locked"
      ? "Waypoint can’t unlock the topic or the access token any more, so nothing is sent. Edit to enter them again."
      : `The last alert didn’t get through: ${LAST_FAILED[problem]}`;

  const hostOf = (server: string): string => {
    try { return new URL(server).host || server; } catch { return server; }
  };
</script>

<script lang="ts">
  import { act } from "$lib/act";
  import { Button } from "$lib/components/ui/button";
  import { ConfirmDialog } from "$lib/components/ui/confirm-dialog";
  import { Input } from "$lib/components/ui/input";
  import { apiCall } from "$lib/contract";
  import { toast } from "svelte-sonner";
  import { tick } from "svelte";

  let { saved, onchange }: { saved: NtfyDestination | null; onchange: (now: NtfyDestination | null) => void } = $props();

  let editing = $state(false);
  let server = $state("");
  let topic = $state("");
  let token = $state("");
  let details = $state(false);
  let removeToken = $state(false);
  let formError = $state("");
  let saving = $state(false);
  let turningOff = $state(false);
  let firstField = $state<HTMLInputElement | null>(null);
  let openButton = $state<HTMLElement | null>(null);

  async function open() {
    server = saved?.server ?? NTFY_SH;
    topic = saved ? (saved.topic ?? "") : randomTopic();
    token = "";
    details = saved?.details ?? false;
    removeToken = false;
    formError = "";
    editing = true;
    await tick();
    firstField?.focus();
  }

  async function close() {
    editing = false;
    token = "";
    await tick();
    openButton?.focus();
  }

  function save(e: SubmitEvent) {
    e.preventDefault();
    formError = "";
    const given = token.trim() || (removeToken ? "" : null);
    return act(async () => {
      onchange(await apiCall<"POST /api/reminders/ntfy">("/api/reminders/ntfy", {
        method: "POST", body: { server: server.trim(), topic: topic.trim(), details, ...(given === null ? {} : { token: given }) },
      }));
      toast.success("Saved. Look for the test alert in the ntfy app.");
      await close();
    }, { busy: (on) => (saving = on), onError: (m) => (formError = m) });
  }

  const turnOff = () => act(async () => {
    await apiCall<"DELETE /api/reminders/ntfy">("/api/reminders/ntfy", { method: "DELETE", failed: "Couldn’t turn ntfy alerts off" });
    onchange(null);
  });
</script>

{#if editing}
  <form class="row flex-col items-stretch gap-4" onsubmit={save} aria-labelledby="ntfy-title">
    <div>
      <p id="ntfy-title" class="font-medium">Alerts through ntfy</p>
      <p class="text-sm text-muted-foreground">Get the same alerts in the ntfy app, from ntfy.sh or a server you run.</p>
    </div>
    <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Server address</span>
      <Input bind:ref={firstField} bind:value={server} inputmode="url" maxlength={200} autocomplete="off" autocapitalize="none" spellcheck={false} /></label>
    <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Topic</span>
      <Input bind:value={topic} maxlength={64} autocomplete="off" autocapitalize="none" spellcheck={false} />
      <span class="text-muted-foreground">Subscribe to this topic in the ntfy app. Treat it like a password.</span></label>
    <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Access token (optional)</span>
      <Input bind:value={token} type="password" maxlength={200} autocomplete="off" spellcheck={false} />
      {#if saved?.has_token}<span class="text-muted-foreground">A token is saved. Leave this empty to keep it.</span>{/if}</label>
    {#if saved?.has_token}
      <label class="flex min-h-11 items-center gap-3 text-sm"><input type="checkbox" class="size-5 shrink-0" bind:checked={removeToken} />Remove the saved token</label>
    {/if}
    <label class="flex items-start gap-3 text-sm"><input type="checkbox" class="size-5 shrink-0" bind:checked={details} />
      <span class="min-w-0"><span class="block font-medium">Include trip details</span>
        <span class="block text-muted-foreground">Flight numbers, places and times. Anyone who can read the topic can read them. When off, an alert only says to open Waypoint.</span></span></label>
    {#if formError}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{formError}</p>{/if}
    <div class="flex flex-wrap gap-2">
      <Button type="submit" disabled={saving}>{saving ? "Sending a test…" : "Save and send a test"}</Button>
      <Button type="button" variant="outline" disabled={saving} onclick={close}>Cancel</Button>
    </div>
  </form>
{:else}
  <div class="row" data-testid="ntfy">
    <div class="min-w-0">
      <p class="font-medium">Alerts through ntfy</p>
      {#if saved}
        <p class="text-sm break-all text-muted-foreground">{[hostOf(saved.server), saved.topic].filter(Boolean).join(" · ")}</p>
        {#if saved.problem}<p class="text-sm text-signal-ink" role="status">{problemText(saved.problem)}</p>{/if}
      {:else}<p class="text-sm text-muted-foreground">Get the same alerts in the ntfy app, from ntfy.sh or a server you run.</p>{/if}
    </div>
    <div class="row-actions">
      {#if saved}
        <Button bind:ref={openButton} variant="outline" aria-label="Edit ntfy alerts" onclick={open}>Edit</Button>
        <Button variant="outline" aria-label="Turn off ntfy alerts" onclick={() => (turningOff = true)}>Turn off</Button>
      {:else}<Button bind:ref={openButton} aria-label="Set up ntfy alerts" onclick={open}>Set up</Button>{/if}
    </div>
  </div>
{/if}

<ConfirmDialog bind:open={turningOff} title="Turn ntfy alerts off?" confirmLabel="Turn off" busyLabel="Turning off…" destructive returnFocus={() => openButton} onconfirm={turnOff}>
  {#snippet description()}
    <p>Alerts stop going to ntfy, and Waypoint forgets the topic and the access token.</p>
  {/snippet}
</ConfirmDialog>
