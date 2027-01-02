<script lang="ts">
  import { act } from "$lib/act";
  import { api } from "$lib/api";
  import { app, route } from "$lib/app.svelte";
  import { Badge } from "$lib/components/ui/badge";
  import { Button } from "$lib/components/ui/button";
  import AiSection from "$lib/components/settings/AiSection.svelte";
  import CostsSection from "$lib/components/settings/CostsSection.svelte";
  import DeleteAccount from "$lib/components/settings/DeleteAccount.svelte";
  import DistanceSection from "$lib/components/settings/DistanceSection.svelte";
  import FlightStatusSection from "$lib/components/settings/FlightStatusSection.svelte";
  import DataSection from "$lib/components/settings/DataSection.svelte";
  import HomeSection from "$lib/components/settings/HomeSection.svelte";
  import GmailSection from "$lib/components/settings/GmailSection.svelte";
  import ImportSection from "$lib/components/settings/ImportSection.svelte";
  import LoungesSection from "$lib/components/settings/LoungesSection.svelte";
  import McpSection from "$lib/components/settings/McpSection.svelte";
  import { Disclosure } from "$lib/disclosure.svelte";
  import { clearRouteCache } from "$lib/driving-routes";
  import { clearSnapshots } from "$lib/map-snapshots";
  import { clearSaved } from "$lib/offline";
  import { endShellSession } from "$lib/offline-shell";
  import OfflineSection from "$lib/components/settings/OfflineSection.svelte";
  import PhotoSharingSettings from "$lib/components/settings/PhotoSharingSettings.svelte";
  import PhotosSection from "$lib/components/settings/PhotosSection.svelte";
  import PhoneRemindersSection from "$lib/components/settings/PhoneRemindersSection.svelte";
  import RemindersSection from "$lib/components/settings/RemindersSection.svelte";
  import { flightStatus, loadFlightStatus } from "$lib/flightstatus.svelte";
  import { onMount } from "svelte";
  import ChevronDown from "@lucide/svelte/icons/chevron-down";
  import UserRound from "@lucide/svelte/icons/user-round";
  import Mail from "@lucide/svelte/icons/mail";
  import Images from "@lucide/svelte/icons/images";
  import SlidersHorizontal from "@lucide/svelte/icons/sliders-horizontal";
  import Bell from "@lucide/svelte/icons/bell";
  import Bot from "@lucide/svelte/icons/bot";
  import Archive from "@lucide/svelte/icons/archive";

  const s = $derived(app.state);
  const onPhone = $derived(s?.on_phone === true);
  const user = $derived(s?.user);
  let signingOut = $state(false);
  let librariesChanged = $state(0);
  let sharingChanged = $state(0);
  const flights = $derived(flightStatus.list);
  const SOURCES = { aerodatabox: "AeroDataBox", flightaware: "FlightAware" } as const;
  const usage = (list: NonNullable<typeof flights>) =>
    list.sources.length > 1 ? `${list.sources.map((x) => `${SOURCES[x.name]} ${x.used} of ${x.limit}`).join(", ")} calls used this month` : `${list.used} of ${list.limit} calls used this month`;
  onMount(loadFlightStatus);
  onMount(() => {
    if (landing && !route.sub) {
      history.replaceState(history.state, "", `${location.pathname}${location.search}#settings/${landing}`);
      route.sub = landing;
      landing = "";
    }
  });

  const GROUPS = [
    { id: "account", label: "Account", icon: UserRound, about: "Your profile and app information." },
    { id: "mail", label: "Mail & review", icon: Mail, about: "Connected mailboxes, email preferences and AI booking extraction." },
    { id: "photos", label: "Photos", icon: Images, about: "Immich libraries whose photos show on the trips their people were on." },
    { id: "travel", label: "Travel preferences", icon: SlidersHorizontal, about: "Home, distances, trip costs and airport lounges." },
    { id: "offline", label: "Offline & notifications", icon: Bell, about: "Saved trips, travel reminders and your calendar subscription." },
    { id: "assistants", label: "Connected assistants", icon: Bot, about: "Manage your assistants and choose what they can access." },
    { id: "backup", label: "Backup & import", icon: Archive, about: "Keep a backup, restore your data or bring in past flights." },
  ] as const;
  type Group = (typeof GROUPS)[number]["id"];
  const OLD_LINKS: Record<string, Group> = { data: "backup" };
  let landing = $state<Group | "">(new URLSearchParams(location.search).has("gmail") ? "mail" : "");
  const sub = $derived(OLD_LINKS[route.sub] ?? route.sub);
  const group = $derived(GROUPS.find((g) => g.id === sub) ?? GROUPS.find((g) => g.id === landing) ?? GROUPS[0]);
  const sections = new Disclosure();
  $effect(() => {
    void route.sub;
    sections.close();
  });
  function choose(): void {
    sections.close();
    sections.button?.focus();
  }

  const signOut = () => act(async () => {
    clearRouteCache();
    clearSnapshots();
    await clearSaved();
    const r = await api<{ redirect: string }>("/auth/logout", { method: "POST" });
    if (!endShellSession()) location.href = r.redirect;
  }, { busy: (on) => (signingOut = on) });
</script>

<svelte:window onkeydown={sections.escape} onclick={sections.outside} />

<div class="mb-8">
  <h1 class="text-display">{group.label}</h1>
  <p class="mt-2 max-w-xl text-sm leading-relaxed text-muted-foreground">{onPhone && group.id === "offline" ? "Saved trips and travel reminders." : group.about}</p>
</div>

<div class="grid min-w-0 gap-6 lg:grid-cols-[15rem_minmax(0,1fr)] lg:gap-8">
  <nav aria-label="Settings sections" class="min-w-0 lg:sticky lg:top-6 lg:self-start">
    <button bind:this={sections.button} type="button" aria-expanded={sections.open} aria-controls="settings-sections" onclick={sections.toggle}
      class="flex min-h-12 w-full items-center gap-3 rounded-2xl border border-border bg-card px-5 py-3 text-sm font-medium outline-none transition-colors hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 lg:hidden">
      <group.icon class="size-4 shrink-0 text-primary" aria-hidden="true" />
      <span class="min-w-0 flex-1 text-left"><span class="sr-only">Settings section:</span> {group.label}</span>
      <ChevronDown class={`size-4 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none ${sections.open ? "rotate-180" : ""}`} aria-hidden="true" />
    </button>
    <ul bind:this={sections.panel} id="settings-sections" class={`mt-2 space-y-1 rounded-2xl border border-border bg-card p-2 lg:mt-0 lg:block ${sections.open ? "" : "hidden"}`}>
      {#each GROUPS as g (g.id)}
        <li><a href={`#settings/${g.id}`} aria-current={group.id === g.id ? "page" : undefined} onclick={choose} class={`flex min-h-12 items-center gap-3 rounded-xl px-3 py-3 text-sm font-medium outline-none transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 ${group.id === g.id ? "bg-primary/10 text-primary" : "text-muted-foreground hover:bg-accent hover:text-foreground"}`}><g.icon class="size-4 shrink-0" aria-hidden="true" />{g.label}</a></li>
      {/each}
    </ul>
  </nav>

<div class="min-w-0 space-y-8">
  {#if group.id === "account"}
  <section aria-labelledby="account-title" class="space-y-2">
    <h2 id="account-title" class="eyebrow px-1">Account</h2>
    <div class="rows">
      {#if user?.local}
        <div class="row">
          <div><p class="font-medium">Running without sign-in</p><p class="text-sm text-muted-foreground">Waypoint isn’t asking anyone to sign in on this machine.</p></div>
          <Badge variant="outline">Local</Badge>
        </div>
      {:else if user}
        <div class="row">
          <div class="min-w-0">
            <p class="text-sm text-muted-foreground">Signed in as</p>
            <p class="truncate font-medium">{user.name || user.email}</p>
            {#if user.name && user.email}<p class="truncate text-sm text-muted-foreground">{user.email}</p>{/if}
          </div>
          <Button variant="outline" disabled={signingOut} onclick={signOut}>{signingOut ? "Signing out…" : "Sign out"}</Button>
        </div>
        <DeleteAccount />
      {:else}
        <div class="row"><p class="font-medium">Not signed in</p></div>
      {/if}
    </div>
  </section>

  <section aria-labelledby="privacy-title" class="space-y-2">
    <h2 id="privacy-title" class="eyebrow px-1">Privacy</h2>
    <dl class="rows">
      <div class="row">
        <dt class="text-muted-foreground">Privacy policy</dt>
        <dd class="font-medium"><a class="-my-1.5 flex min-h-11 items-center underline underline-offset-2" href="https://anthonypluth.github.io/Waypoint/privacy/policy/" target="_blank" rel="noopener noreferrer">Read the policy</a></dd>
      </div>
    </dl>
  </section>

  <section aria-labelledby="about-title" class="space-y-2">
    <h2 id="about-title" class="eyebrow px-1">Advanced: for whoever runs Waypoint</h2>
    <dl class="rows">
      <div class="row"><dt class="text-muted-foreground">Version</dt><dd class="code normal-case">{s?.version}</dd></div>
      <div class="row"><dt class="text-muted-foreground">Database</dt><dd class="font-medium">Postgres</dd></div>
      {#if flights}
        <div class="row" data-testid="flight-status-usage">
          <dt class="text-muted-foreground">Flight status</dt>
          <dd class="font-medium">{flights.enabled ? usage(flights) : "Live flight status is off. See below for how to turn it on."}</dd>
        </div>
      {/if}
    </dl>
  </section>

  <FlightStatusSection />
  {:else if group.id === "mail"}
    <GmailSection />

    <AiSection />
  {:else if group.id === "photos"}
    <PhotosSection onchange={() => (librariesChanged += 1)} sharing={sharingChanged} />

    <PhotoSharingSettings refresh={librariesChanged} onchange={() => (sharingChanged += 1)} />
  {:else if group.id === "travel"}
    <HomeSection />

    <DistanceSection />

    <CostsSection />

    <LoungesSection />

  {:else if group.id === "offline"}
    <OfflineSection />

    {#if onPhone}<PhoneRemindersSection />{:else}<RemindersSection />{/if}
  {:else if group.id === "assistants"}
    <McpSection />
  {:else}
    <DataSection />

    <ImportSection />
  {/if}
</div>
</div>
