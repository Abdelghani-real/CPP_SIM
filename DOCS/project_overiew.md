# MVP tasks and features and user stories

## Consumer-Producer Problem

A classic **synchronization** challenge where a producer thread generates data into a _shared, fixed-size buffer_ while a consumer thread removes it. The core problem is coordinating them so the producer **does not add to a full buffer**, the consumer **does not read from an empty one**, and both **do not corrupt shared data by accessing it simultaneously**.

## Semaphore

A **signaling variable** used to **_control access_** to shared resources across multiple concurrent threads. It uses an _integer counter_ with two _atomic operations_ (wait to decrement and block if zero, signal to increment and wake waiting threads) to enforce mutual exclusion and coordinate execution order.

### user stories

- The user entered the website and tried the default **cosnumer-producer problem** animation & visuals.
- The user watched each process **status** (running, waiting, blocked).
- The user tried to simulate **different cases** with different number of consumers or producers or different buffer size.
- The user saved the case he created as a **file** and gave it a name.
- The user **_resumed_** the case he created and the status that he stopped at.
- The user **slowed down** the animations & visuals.
- The user **sped up** the animations & visuals
- the user sent a message to the **_chatbot_** to ask a question about OS-related topics.
- the user asked the chatbot to **explain** the current consumer-producer case cenario
- the user asked the chatbot to **add/delete/edit** the cenario
- the user asked the chatbot to **slow-down/speed-up/pause/resume** the case
