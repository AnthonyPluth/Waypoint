<script lang="ts">
  import type { LoyaltyEntry } from "$lib/api-types";
  import BookingActions from "$lib/components/BookingActions.svelte";
  import BookingDetailBody from "$lib/components/BookingDetailBody.svelte";
  import LoyaltyNumber from "$lib/components/LoyaltyNumber.svelte";
  import PlaceTime from "$lib/components/PlaceTime.svelte";
  import { Badge } from "$lib/components/ui/badge";
  import { type BookingActions as Changes } from "$lib/booking-menu";
  import { dayLabel, loyaltyNumbers, type Card, type TripTraveller } from "$lib/trips";

  type Props = {
    card: Card; everyone: TripTraveller[]; now: number; over: boolean; canChange: boolean; loyalty: LoyaltyEntry[]; changes: Changes;
    onchanged: () => Promise<void> | void; withTimes?: boolean; datesShown?: boolean; timesShown?: boolean; lounges?: boolean; status?: boolean;
  };
  let { card, everyone, now, over, canChange, loyalty, changes, onchanged, withTimes = false, datesShown = false, timesShown = datesShown, lounges = true, status = true }: Props = $props();

  const staticDemo = import.meta.env.MODE === "demo";
  const links = $derived(!over || staticDemo);
</script>

<BookingDetailBody {card} {everyone} {canChange} {withTimes} {datesShown} {timesShown} {lounges} onedit={changes.onedit} onmove={changes.onmove} onremove={changes.onremove}>
  {#snippet above()}
    {#if links && card.timesDiffer}<p class="text-sm font-medium" data-times-differ><Badge variant="secondary">Times differ between bookings</Badge> <span class="text-muted-foreground">Each booking’s times are listed here.</span></p>{/if}
  {/snippet}
  {#snippet below()}
    {#each card.segments as s (s.id)}
      {#if s.days.length}
        <div class="text-sm" data-itinerary>
          <h3 class="text-sm font-medium text-muted-foreground">Itinerary</h3>
          <ol class="mt-1.5 flex flex-col gap-2">
            {#each s.days as d (d.day)}
              <li class="flex flex-wrap items-baseline justify-between gap-x-3" data-day={d.day}>
                <span class="break-words"><span class="text-muted-foreground">Day {d.day} · {dayLabel(`${d.date}T00:00`)}</span>{" "}<span class="font-medium">{#if d.sea}Sea day{:else}{d.stops.map((p) => p.name).join(", ")}{/if}</span></span>
                {#if !d.sea}
                  <span class="text-muted-foreground">
                    {#each d.stops as p, i (i)}
                      {#if i}<br />{/if}
                      {#if p.arrive_local}arrives <PlaceTime local={p.arrive_local} />{#if p.depart_local}, leaves <PlaceTime local={p.depart_local} />{/if}
                      {:else if p.depart_local}leaves <PlaceTime local={p.depart_local} />
                      {:else if p.recorded}In port
                      {:else}Time not recorded{/if}
                    {/each}
                  </span>
                {/if}
              </li>
            {/each}
          </ol>
        </div>
      {/if}
      {@const numbers = loyaltyNumbers(s, loyalty)}
      {#if !over && numbers.length}
        <div>
          <h3 class="text-sm font-medium text-muted-foreground">Loyalty</h3>
          <ul class="mt-1.5 flex flex-col gap-1" data-membership>
            {#each numbers as entry (entry.id)}<li class="text-sm text-muted-foreground">{entry.program} <LoyaltyNumber {entry} /></li>{/each}
          </ul>
        </div>
      {/if}
    {/each}
  {/snippet}
  {#snippet footer()}
    {#if links || canChange}
      {#each card.segments as s (s.id)}
        {#if card.segments.length > 1}<p class="-mb-2 text-sm font-medium text-muted-foreground" data-booking-actions>Booking {s.confirmation ?? "without a code"}</p>{/if}
        <BookingActions {card} segment={s} {now} {links} {canChange} {changes} {onchanged} {status} />
      {/each}
    {/if}
  {/snippet}
</BookingDetailBody>
