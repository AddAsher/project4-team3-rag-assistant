# React Development: Course Guide

React Development is an intermediate course in the Web Development category, taught by Hannah Lee.
Learners build a help-desk ticket queue. The course takes seven weeks at about six hours a week.

## Prerequisites

- Good knowledge of JavaScript: functions, arrays, objects and promises.
- Basic HTML and CSS. Responsive Web Design covers what is needed.
- Node.js, in a version that still receives support.

TypeScript is not required. Learners who want to use it can take TypeScript Essentials first.

## Module 1: Components

A React component is a function that returns markup. The ticket dashboard is split into a SearchBar,
a StatusFilter, a TicketList and a TicketRow. Data is passed down with props, and each row uses the
ticket id as its key so that React can track rows between renders.

## Module 2: State and events

State is data that changes over time. Learners keep the search text and the selected status in state
with `useState`. The visible tickets are calculated from those two values and are not stored as a
second copy, because two copies can stop matching each other.

```jsx
# This line starts with a hash but is code, not a heading.
const visible = tickets.filter((ticket) => ticket.status === status);
```

## Module 3: Feedback

Users must always know what happened. When a search finds nothing, the page names the search and
offers to clear the filters. While data loads, a placeholder keeps the layout from jumping. Every
input needs a visible label, and the number of results is announced to screen readers.

## Assessment

| Part | Weight | Due |
|---|---|---|
| Component exercise | 20% | End of week 2 |
| Peer code review | 10% | End of week 5 |
| Ticket queue project | 70% | End of week 7 |

The pass mark is 70%. The peer code review can't be handed in late, because another learner is waiting
for it. This is stricter than the general late submission rule.

## Getting help

Hannah Lee holds office hours on Thursdays from 16:00 to 17:00.
