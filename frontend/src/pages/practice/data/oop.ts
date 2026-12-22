import { rowsToQuestions, type PracticeTopic, type Row } from '../types';

const rows: Row[] = [
  ['Design a Parking Lot', 'M', 'LLD,Inheritance,Enums', 'Amazon,Microsoft,Uber,Flipkart', 'Model levels, spots of different sizes, vehicles, tickets and fee calculation. Support park, unpark and "is there a free spot?".', 'Vehicle hierarchy, Spot size enum, a Ticket with entry time.'],
  ['Design an Elevator System', 'H', 'LLD,State,Scheduling', 'Amazon,Microsoft,Google,Uber', 'Model one or more elevators, floor requests and a scheduling strategy that picks the best elevator.'],
  ['Design a Library Management System', 'M', 'LLD,Composition', 'Amazon,Microsoft,Adobe', 'Books, members, copies, loans and fines. Support search, checkout, return and reservation.'],
  ['Design Tic-Tac-Toe', 'M', 'LLD,Game', 'Amazon,Google,Microsoft', 'A board, two players, a move method and a winner check that runs in O(1) per move.', 'Keep row, column and diagonal counters.'],
  ['Design Chess', 'H', 'LLD,Polymorphism', 'Amazon,Microsoft,Google', 'Model board, pieces with their own movement rules, players, move validation and check detection.'],
  ['Design a Deck of Cards / Blackjack', 'M', 'LLD,Encapsulation', 'Amazon,Microsoft,Adobe', 'Model cards, a deck with shuffle and deal, hands and the rules of a simple card game.'],
  ['Design an ATM', 'M', 'LLD,State pattern', 'Amazon,Microsoft,Flipkart', 'Support card insertion, PIN check, balance, withdraw and deposit with cash-denomination limits.'],
  ['Design a Vending Machine', 'M', 'LLD,State pattern', 'Amazon,Microsoft,Adobe', 'Products, slots, coins, selection and dispensing with change, modelled as a state machine.'],
  ['Design a Hotel Booking System', 'M', 'LLD,Interfaces', 'Amazon,Microsoft,Booking', 'Rooms of different types, guests, reservations over date ranges, availability search and cancellation.'],
  ['Design a Ride-Sharing (Cab Booking) System', 'H', 'LLD,Strategy', 'Uber,Amazon,Flipkart', 'Riders, drivers, ride requests, driver matching strategy and fare calculation.'],
  ['Design a Splitwise (Expense Sharing)', 'H', 'LLD,Graph', 'Amazon,Uber,Flipkart,Google', 'Users, groups, equal / exact / percent splits and a "who owes whom" balance sheet.'],
  ['Design a Logger with Levels', 'M', 'LLD,Singleton,Observer', 'Amazon,Microsoft,Google', 'A logging library with levels, multiple sinks (console, file) and a configurable format.'],
  ['Design a Rate Limiter', 'M', 'LLD,Algorithms', 'Amazon,Google,Stripe,Uber', 'Allow at most N requests per user per time window. Compare fixed window, sliding window and token bucket.'],
  ['Design an LRU Cache Class', 'M', 'LLD,Data structures', 'Amazon,Facebook,Google,Microsoft', 'A generic cache with capacity, get, put and least-recently-used eviction, all in O(1).'],
  ['Design a Notification System', 'M', 'LLD,Observer,Strategy', 'Amazon,Uber,Microsoft', 'Send notifications over email, SMS and push using a common interface; users choose their channels.'],
  ['Design a File System', 'M', 'LLD,Composite', 'Amazon,Google,Microsoft,Dropbox', 'Directories and files with create, read, ls and a path-based API. Use the composite pattern.'],
  ['Design a Text Editor with Undo / Redo', 'M', 'LLD,Command pattern', 'Amazon,Google,Microsoft,Adobe', 'Insert, delete, undo and redo operations on a document.'],
  ['Design a Movie Ticket Booking System', 'H', 'LLD,Concurrency', 'Amazon,Uber,Flipkart,BookMyShow', 'Theatres, shows, seats, locking a seat while paying, and avoiding double booking.'],
  ['Design a Snake and Ladder Game', 'E', 'LLD,Game', 'Amazon,Flipkart,Uber', 'Board, snakes, ladders, dice and players taking turns until someone wins.'],
  ['Implement Iterator for Nested List', 'M', 'Iterator pattern', 'Facebook,Amazon,Google', 'Implement next() and hasNext() over a list that contains integers and lists of integers.'],
  ['Design a Shape Hierarchy', 'E', 'Polymorphism,Abstract classes', 'Microsoft,Adobe,TCS,Infosys', 'Create an abstract Shape with area() and perimeter(), then Circle, Rectangle and Triangle.'],
  ['Explain and Apply SOLID Principles', 'M', 'SOLID,Refactoring', 'Amazon,Microsoft,Google,Adobe', 'Take a class that mixes several responsibilities and refactor it to follow each of the five SOLID principles.'],
  ['Implement a Singleton, Factory and Builder', 'M', 'Design patterns', 'Amazon,Microsoft,Adobe,Oracle', 'Write a thread-safe singleton, a factory that returns different payment methods and a builder for a complex object.'],
  ['Design a Bank Account System', 'E', 'Encapsulation,Exceptions', 'Amazon,Microsoft,TCS,Infosys', 'Accounts, deposit, withdraw, transfer, insufficient-funds errors and a transaction history.'],
  ['Design a Pub-Sub / Event Bus', 'M', 'Observer,Generics', 'Amazon,Google,Microsoft', 'Publishers send events on topics, subscribers register callbacks, with unsubscribe support.'],
];

const topic: PracticeTopic = {
  id: 'oop',
  label: 'OOP & Design',
  blurb: 'Class design, SOLID, and low-level design problems.',
  color: '#1864ab',
  cheatsheet: {
    summary:
      'Object-oriented design questions test how you break a problem into classes with clear responsibilities. Start from the nouns (classes) and verbs (methods), keep data private, depend on interfaces, and explain the trade-offs you made.',
    recognise: [
      '"Design a ... system" with entities, rules and operations (parking lot, library, ATM).',
      '"Extensible", "add new types later": interfaces and polymorphism.',
      '"Different behaviours at runtime": strategy or state pattern.',
      'Concurrency hints: locks, double booking, thread safety.',
    ],
    patterns: [
      {
        name: 'A 5-step approach',
        idea: '1) Clarify requirements and scope. 2) List entities and relationships. 3) Define class responsibilities and public methods. 4) Write the core flow in code. 5) Discuss extensions, concurrency and edge cases.',
      },
      {
        name: 'Four pillars',
        idea: 'Encapsulation (hide state, expose behaviour), abstraction (interfaces), inheritance (is-a, use sparingly), polymorphism (one call, many behaviours).',
      },
      {
        name: 'SOLID',
        idea: 'Single responsibility, Open/closed, Liskov substitution, Interface segregation, Dependency inversion. Prefer composition over inheritance.',
      },
      {
        name: 'Strategy',
        idea: 'Swap an algorithm behind an interface (fare calculation, driver matching, rate-limit policy).',
        code: 'class PricingStrategy(ABC):\n    @abstractmethod\n    def fare(self, km: float) -> float: ...\nclass Ride:\n    def __init__(self, strategy: PricingStrategy):\n        self.strategy = strategy',
      },
      {
        name: 'State',
        idea: 'Model machines (ATM, vending, elevator) as states with allowed transitions; each state class handles the events.',
      },
      {
        name: 'Observer, Factory, Singleton, Builder, Command, Composite',
        idea: 'Observer = notify subscribers. Factory = create objects without naming the class. Singleton = one instance. Builder = step-by-step construction. Command = undoable actions. Composite = tree of files / folders.',
      },
    ],
    methods: [
      ['class A(ABC): @abstractmethod', 'Abstract base class in Python'],
      ['@property, @staticmethod, @classmethod', 'Accessors and utilities'],
      ['__init__, __repr__, __eq__, __hash__', 'Object protocol'],
      ['enum.Enum', 'Types, sizes, states'],
      ['dataclasses.dataclass', 'Boilerplate-free value objects'],
      ['threading.Lock', 'Protect shared state'],
      ['Java: interface, abstract class, final; JS: class, extends, #private', 'The same ideas in other languages'],
    ],
    complexity: [
      ['Choice of data structure per operation', 'State it for every method (e.g. O(1) lookup by id with a dict)'],
      ['Searching free spots / drivers', 'Heap or per-type sets to avoid scanning everything'],
      ['Lock granularity', 'Per resource, not one global lock'],
    ],
    pitfalls: [
      'Starting to code before clarifying requirements.',
      'God classes that do everything. Split by responsibility.',
      'Deep inheritance trees. Prefer composition and interfaces.',
      'Public mutable fields instead of methods that protect invariants.',
      'Ignoring concurrency when the problem involves booking or shared resources.',
      'Over-engineering with patterns nobody asked for. Name a pattern only when it solves a stated need.',
    ],
    roadmap: [
      'Warm up with small hierarchies: Shape Hierarchy, Bank Account, Snake and Ladder, Tic-Tac-Toe.',
      'Learn the patterns by use: Logger (singleton / observer), Notification (strategy), Pub-Sub, Text Editor undo (command).',
      'Classic systems: Parking Lot, Library, Vending Machine, ATM, File System.',
      'Harder scheduling and booking: Elevator, Hotel Booking, Movie Tickets, Cab Booking.',
      'Practise explaining SOLID by refactoring and justify each design decision aloud.',
    ],
  },
  questions: rowsToQuestions('oop', rows),
};

export default topic;
