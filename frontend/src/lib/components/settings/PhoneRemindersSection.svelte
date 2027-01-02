<script lang="ts">
  import { act, errMsg } from "$lib/act";
  import type { Reminders } from "$lib/api-types";
  import { Button } from "$lib/components/ui/button";
  import { apiCall } from "$lib/contract";
  import { phoneReminders, type PhoneReminders } from "$lib/offline-shell";
  import { onMount } from "svelte";

  const KINDS = [
    { id: "check_in", name: "Check-in opens", about: "24 hours before each flight." },
    { id: "day_of", name: "Day-of summary", about: "Today’s bookings at 7:00, wherever you are." },
  ] as const;
  type Kind = (typeof KINDS)[number]["id"];

  let chosen = $state<Pick<Reminders, Kind> | null>(null);
  let iphone = $state<PhoneReminders | null>(null);
  let loaded = $state(false);
  let problem = $state("");
  let busy = $state(false);

  const allowed = $derived(iphone?.permission === "allowed");
  const denied = $derived(iphone?.permission === "denied");
  const on = $derived({ check_in: allowed && !!chosen?.check_in, day_of: allowed && !!chosen?.day_of });
  const failed = $derived(!!iphone && !iphone.set && (on.check_in || on.day_of));

  async function load() {
    try {
      iphone = await phoneReminders("state");
      if (iphone) chosen = await apiCall<"GET /api/reminders">("/api/reminders");
      problem = "";
      loaded = true;
    } catch (err) { problem = errMsg(err); }
  }
  onMount(load);

  const returned = () => { if (document.visibilityState === "visible") void load(); };

  async function save({ check_in, day_of }: Record<Kind, boolean>) {
    chosen = await apiCall<"POST /api/reminders">("/api/reminders", { method: "POST", body: { check_in, day_of }, failed: "Couldn’t save that" });
  }

  async function choose(kind: Kind, box: HTMLInputElement) {
    const wanted = { ...on, [kind]: box.checked };
    await act(async () => {
      const before = chosen, asks = wanted[kind] && !allowed;
      await save(wanted);
      iphone = await phoneReminders(asks ? "allow" : "state");
      if (asks && !allowed && before) await save(before);
    }, { busy: (now) => (busy = now) });
    box.checked = on[kind];
  }

  const openSettings = () => act(async () => { iphone = await phoneReminders("settings"); });
  const setAgain = () => act(async () => { iphone = await phoneReminders("state"); }, { busy: (now) => (busy = now) });
</script>

<svelte:document onvisibilitychange={returned} />

<section aria-labelledby="reminders-title" class="space-y-2">
  <h2 id="reminders-title" class="eyebrow px-1">Reminders</h2>
  <div class="rows">
    {#if problem}
      <div class="row"><p class="text-sm text-signal-ink" role="status">{problem}</p><Button variant="outline" onclick={load}>Try again</Button></div>
    {:else if !loaded}
      <div class="row"><p class="text-sm text-muted-foreground">Loading…</p></div>
    {:else if !iphone}
      <div class="row"><p class="text-sm text-muted-foreground">Reminders can’t be set here.</p></div>
    {:else}
      {#if denied}
        <div class="row">
          <div class="min-w-0" role="status"><p class="font-medium">Notifications are off for Waypoint</p><p class="text-sm text-muted-foreground">No reminders come until you allow them in the iPhone’s Settings.</p></div>
          <Button variant="outline" onclick={openSettings}>Open Settings</Button>
        </div>
      {:else if failed}
        <div class="row">
          <p class="text-sm text-signal-ink" role="status">The iPhone couldn’t set all your reminders.</p>
          <Button variant="outline" disabled={busy} onclick={setAgain}>Try again</Button>
        </div>
      {/if}
      {#each KINDS as kind (kind.id)}
        <label class={`row flex-nowrap ${denied ? "" : "cursor-pointer"}`}>
          <span class="min-w-0"><span class="block font-medium">{kind.name}</span><span class="block text-sm text-muted-foreground">{kind.about}</span></span>
          <input type="checkbox" class="size-5 shrink-0" checked={on[kind.id]} disabled={busy || denied} onchange={(e) => choose(kind.id, e.currentTarget)} />
        </label>
      {/each}
    {/if}
  </div>
</section>
