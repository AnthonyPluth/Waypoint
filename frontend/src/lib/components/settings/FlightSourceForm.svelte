<script lang="ts">
  import { act, errMsg } from "$lib/act";
  import type { FlightStatusPause } from "$lib/api-types";
  import { Button } from "$lib/components/ui/button";
  import { Input } from "$lib/components/ui/input";
  import { apiCall } from "$lib/contract";
  import { loadFlightStatus } from "$lib/flightstatus.svelte";
  import { toast } from "svelte-sonner";
  import { onMount } from "svelte";

  type Source = "flightaware" | "aerodatabox";
  type Loaded = { has_key: boolean; limit: number; used: number; month: string; paused: FlightStatusPause | null };

  const COPY = {
    flightaware: {
      name: "FlightAware", variable: "WAYPOINT_FLIGHTAWARE_KEY",
      intro: "Gates, terminals and baggage claim for flights about two days out or less, from FlightAware’s AeroAPI.",
      sent: "Once a key is set, Waypoint asks FlightAware (aeroapi.flightaware.com) about each flight that is within about two days: only its flight number and a time window around its departure go, never a name or a confirmation code. If FlightAware has no such flight, or fails, Waypoint asks AeroDataBox when that is set up. AeroAPI charges per request, with a monthly free allowance, and its personal-use terms apply: check FlightAware’s current price and terms. Waypoint stops asking for the rest of the month once the monthly limit below is used.",
    },
    aerodatabox: {
      name: "AeroDataBox", variable: "WAYPOINT_AERODATABOX_KEY",
      intro: "Live status for every flight, and for flights further out than FlightAware answers, from AeroDataBox through RapidAPI. When Waypoint has a public https address, it also sends alerts for gate, delay and baggage changes.",
      sent: "Once a key is set, Waypoint asks AeroDataBox (through RapidAPI) about each flight it is watching: only its flight number and its local departure date go, never a name or a confirmation code. Subscribe to AeroDataBox on RapidAPI first; the free plan allows 400 calls a month. For alerts, AeroDataBox gets the flight number and a secret address of your Waypoint to send them to, and Waypoint buys the credits they use from the same monthly limit. Waypoint stops asking for the rest of the month once the monthly limit below is used.",
    },
  } as const;

  let { source }: { source: Source } = $props();
  const copy = $derived(COPY[source]);
  const path = $derived(`/api/${source}-settings` as const);

  let saved = $state<Loaded | null>(null);
  let problem = $state("");
  let limit = $state<string | number>("");
  let formError = $state("");
  let saving = $state(false);

  const adopt = (s: Loaded) => { saved = s; limit = String(s.limit); };
  const get = (): Promise<Loaded> => (source === "flightaware"
    ? apiCall<"GET /api/flightaware-settings">("/api/flightaware-settings")
    : apiCall<"GET /api/aerodatabox-settings">("/api/aerodatabox-settings"));
  const post = (body: { limit: number }): Promise<Loaded> => (source === "flightaware"
    ? apiCall<"POST /api/flightaware-settings">("/api/flightaware-settings", { method: "POST", body })
    : apiCall<"POST /api/aerodatabox-settings">("/api/aerodatabox-settings", { method: "POST", body }));

  async function load() {
    try { adopt(await get()); problem = ""; }
    catch (err) { problem = errMsg(err); }
  }
  onMount(load);

  const at = (t: string) => new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(new Date(t));
  function pausedText(p: FlightStatusPause): string {
    if (p.reason === "limit") return `Monthly limit reached: ${copy.name} isn’t asked again until ${new Date(p.until).toLocaleDateString(undefined, { month: "short", day: "numeric" })}.`;
    if (p.reason === "key") return `${copy.name} didn’t accept the key, so it isn’t asked until ${at(p.until)}. Set the right one as ${copy.variable} on the server, then restart Waypoint to try now.`;
    return `${copy.name} says Waypoint has made too many requests, so it isn’t asked until ${at(p.until)}.`;
  }

  async function save(e: SubmitEvent) {
    e.preventDefault();
    formError = "";
    if (String(limit).trim() === String(saved?.limit)) { formError = "Change the monthly limit first."; return; }
    await act(async () => {
      adopt(await post({ limit: Number(limit) }));
      toast.success(`${copy.name} settings saved`);
      void loadFlightStatus();
    }, { busy: (on) => (saving = on), onError: (m) => (formError = m) });
  }
</script>

<div class="space-y-2">
  <h3 id="{source}-title" class="px-1 text-base font-medium">{copy.name}</h3>
  <p class="px-1 text-sm text-muted-foreground">{copy.intro}</p>
  <details class="px-1 text-sm text-muted-foreground"><summary class="cursor-pointer py-1">What is sent, and what it costs</summary><p class="mt-2">{copy.sent}</p></details>
  <div class="rows" data-path={path}>
    {#if problem}
      <div class="row"><p class="text-sm text-signal-ink" role="status">{problem}</p><Button variant="outline" onclick={load}>Try again</Button></div>
    {:else if !saved}
      <div class="row"><p class="text-sm text-muted-foreground">Loading…</p></div>
    {:else}
      <form class="row flex-col items-stretch gap-4" onsubmit={save} aria-labelledby="{source}-title">
        {#if !saved.has_key}<p class="text-sm break-words text-muted-foreground" data-testid="{source}-off">{copy.name} is off. To turn it on, set <code class="text-foreground">{copy.variable}</code> in Infisical or the server’s environment, then restart Waypoint.</p>{/if}
        <label class="flex flex-col gap-1.5 text-sm"><span class="font-medium">Monthly limit</span>
          <Input bind:value={limit} type="number" inputmode="numeric" min={1} max={100000} autocomplete="off" />
          <span class="text-muted-foreground">Requests Waypoint may make this month before it pauses until the next.</span></label>
        <p class="text-sm" data-testid="{source}-usage">{saved.used} of {saved.limit} requests used this month</p>
        {#if saved.paused}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="status" data-testid="{source}-paused">{pausedText(saved.paused)}</p>{/if}
        {#if formError}<p class="rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{formError}</p>{/if}
        <div><Button type="submit" disabled={saving}>{saving ? "Saving…" : "Save"}</Button></div>
      </form>
    {/if}
  </div>
</div>
