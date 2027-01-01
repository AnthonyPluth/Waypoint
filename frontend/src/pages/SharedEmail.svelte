<script lang="ts">
  import SharedBookings from "$lib/components/SharedBookings.svelte";
  import { Button } from "$lib/components/ui/button";
  import { openShare } from "$lib/shared-email.svelte";
  import { leaveShare, readAgain } from "$lib/sharing";

  const share = $derived(openShare());
  const outcome = $derived(share?.outcome);

  $effect(() => {
    const shown = share;
    return () => { if (shown) leaveShare(shown); };
  });
</script>

<h1 class="mb-4 text-display">Shared email</h1>

{#if share && outcome}
  {#if outcome.state === "reading"}
    <div class="flex max-w-3xl flex-col gap-4">
      <div class="flex flex-col gap-1.5" role="status">
        <p class="text-lg">Reading your email…</p>
        <p class="text-muted-foreground">This can take up to half a minute. You don’t have to wait here: what Waypoint finds will be in Review.</p>
      </div>
      <div class="flex flex-col gap-3" role="progressbar" aria-busy="true" aria-label="Reading your email">
        <div class="h-20 animate-pulse rounded-booking bg-muted motion-reduce:animate-none"></div>
        <div class="h-56 animate-pulse rounded-booking bg-muted motion-reduce:animate-none"></div>
      </div>
    </div>
  {:else if outcome.state === "failed"}
    <div class="flex max-w-prose flex-col items-start gap-4">
      <p class="w-full rounded-lg bg-signal-soft p-3 text-sm text-signal-ink" role="alert">{outcome.message}</p>
      <Button onclick={() => void readAgain(share)}>Try again</Button>
    </div>
  {:else}
    {#key outcome}<SharedBookings found={outcome.found} bookings={outcome.bookings} onagain={() => void readAgain(share)} ondecided={(all) => (share.decided = all)} />{/key}
  {/if}
{/if}
