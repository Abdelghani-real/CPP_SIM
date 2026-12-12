import type { PresetConfig } from "../types/simulation";

export const DEFAULT_PRESETS: PresetConfig[] = [
  {
    id: 1,
    slug: "balanced-default",
    name: "Balanced (Default)",
    file_name: "Default_Bounded_Buffer.json",
    description:
      "2 producers and 2 consumers sharing a 6-slot buffer at equal 1.0x speed.",
    producer_count: 2,
    consumer_count: 2,
    buffer_capacity: 6,
    default_producer_speed: 1.0,
    default_consumer_speed: 1.0,
    is_default: true,
  },
  {
    id: 2,
    slug: "fast-producer-overflow",
    name: "Fast Producers / Slow Consumers",
    file_name: "Fast_Producer_Overflow.json",
    description:
      "Demonstrates producers blocking on the empty semaphore when the buffer becomes full.",
    producer_count: 3,
    consumer_count: 1,
    buffer_capacity: 4,
    default_producer_speed: 2.0,
    default_consumer_speed: 0.5,
    is_default: false,
  },
  {
    id: 3,
    slug: "fast-consumer-underflow",
    name: "Slow Producers / Fast Consumers",
    file_name: "Fast_Consumer_Underflow.json",
    description:
      "Demonstrates consumers blocking on the full semaphore when the buffer is empty.",
    producer_count: 1,
    consumer_count: 3,
    buffer_capacity: 4,
    default_producer_speed: 0.5,
    default_consumer_speed: 2.0,
    is_default: false,
  },
  {
    id: 4,
    slug: "high-mutex-contention",
    name: "High Mutex Contention",
    file_name: "High_Mutex_Contention.json",
    description:
      "4 producers and 4 consumers competing for a tight 2-slot buffer to highlight FIFO mutex queuing.",
    producer_count: 4,
    consumer_count: 4,
    buffer_capacity: 2,
    default_producer_speed: 1.5,
    default_consumer_speed: 1.5,
    is_default: false,
  },
  {
    id: 5,
    slug: "single-slot-handoff",
    name: "Single-Slot Rendezvous",
    file_name: "Single_Slot_Rendezvous.json",
    description:
      "Capacity-1 buffer enforcing strict alternating handoff between 1 producer and 1 consumer.",
    producer_count: 1,
    consumer_count: 1,
    buffer_capacity: 1,
    default_producer_speed: 1.0,
    default_consumer_speed: 1.0,
    is_default: false,
  },
];
