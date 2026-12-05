# Cypher Circle: A Social Network on a Neo4j Property Graph

::: authors
Tejas Chakkarwar | Student ID: 018957510 | tejas.chakkarwar@sjsu.edu
Daniel Nguyen | Student ID: 017159831 | daniel.nguyen03@sjsu.edu
Thanh Trung Nguyen | Student ID: 017169724 | thanhtrung.nguyen01@sjsu.edu
:::

::: center
CS157C NoSQL Database Systems, San José State University, Fall 2026
Source code: https://github.com/Tejas-Chakkarwar/Cypher-Circle
:::

::: abstract
Social networks are naturally modeled as graphs, in which people are nodes and their relationships are edges. This report presents Cypher Circle, a social networking application whose data is stored as a property graph in Neo4j 5.26 and whose application interface is written in Python. The graph is populated from the public SNAP ego-Twitter dataset: 3,187 users, 60,991 directed follow relationships, and 86 user-curated circles taken from 23 ego networks, for a total of 3,273 nodes and 62,290 relationships. Because the dataset contains only numeric identifiers, the team generated descriptive profile attributes deterministically and documents them separately from the public data. The application provides a console interface and a web interface over a shared service layer, and both implement all thirteen required use cases, from registration and profile management to two-hop friend recommendations and directed shortest-path degrees of separation. Every operation is a named, parameterized Cypher query. The report describes the property graph schema, the preparation and loading of the dataset, and the evidence for each use case, and closes with the architecture, security measures, and the 150 automated tests that verify the system.
:::

## I. Introduction

Graph databases store relationships as first-class data, which makes them well suited to questions that relational systems answer only through repeated joins: who a person follows, who follows them, which people two users have in common, and how many steps separate two members of a network. The objective of this project was to design and implement a social networking application on Neo4j that answers such questions directly in Cypher, using a real public dataset and an application interface through which users perform every operation, without writing queries in the Neo4j Browser.

Cypher Circle meets this objective with the following contributions:

- A property graph model with two node labels and two directed relationship types that supports all thirteen required use cases (Section III).
- A deterministic pipeline that downloads, verifies, filters, cleans, enriches, and loads the SNAP ego-Twitter dataset, and that clearly separates public data from team-generated attributes (Section IV).
- Two interfaces, a Rich console application and a Flask web application, that share one service layer and expose every use case (Section V).
- A single module of named, parameterized Cypher queries, a test suite of 150 automated tests, and continuous integration that loads the dataset into Neo4j on every change (Sections VI to VIII).

The remainder of this report is organized as follows. Section II lists the team and its responsibilities. Section III presents the property graph schema, and Section IV the dataset, its preparation, and its loading. Section V provides the evidence for each use case. Sections VI to IX describe the architecture, security, testing, and setup. Section X discusses limitations, and Section XI concludes.

## II. Team Information

Table I lists the members of the team, and Table II summarizes the division of work. Each member developed and committed the components listed for them in the shared repository.

Table: Team members

| Name | Student ID | Email | GitHub account |
|---|---|---|---|
| Tejas Chakkarwar | 018957510 | tejas.chakkarwar@sjsu.edu | `Tejas-Chakkarwar` |
| Daniel Nguyen | 017159831 | daniel.nguyen03@sjsu.edu | `deeedaniel` |
| Thanh Trung Nguyen | 017169724 | thanhtrung.nguyen01@sjsu.edu | `Tofuu2212` |

### A. Team Responsibilities

Table: Division of responsibilities

| Member | Responsibilities | Principal files |
|---|---|---|
| Tejas Chakkarwar | Property graph model, Cypher queries, Neo4j access layer, recommendation and graph-traversal logic, dataset pipeline and loading, Docker setup, continuous integration | `queries.py`, `db.py`, `graph_service.py`, `models.py`, `scripts/download_dataset.py`, `scripts/preprocess.py`, `scripts/load_data.py`, `docker-compose.yml`, `Makefile` |
| Daniel Nguyen | Flask web interface, network visualization, report generation tooling | `web.py`, `web_templates/`, `web_static/`, `viz_service.py`, `scripts/build_report.py` |
| Thanh Trung Nguyen | Rich console interface, authentication, profile and search services, input validation, packaging | `cli.py`, `auth_service.py`, `profile_service.py`, `search_service.py`, `validation.py`, `scripts/package_project.py` |

## III. Property Graph Schema

The schema represents people as `User` nodes, Twitter lists as `Circle` nodes, follows as directed `FOLLOWS` relationships, and list membership as `IN_CIRCLE` relationships. Fig. 1 shows the node labels, relationship types, relationship directions, and properties, and Tables III and IV describe them in detail.

![Property graph schema of Cypher Circle. A FOLLOWS relationship is directed from the follower to the followed user and records when the follow began; an IN_CIRCLE relationship is directed from a user to a circle.](diagrams/schema.png)

### A. Node Labels

Table: Node labels and their properties

| Label | Property | Type | Description |
|---|---|---|---|
| `User` | `username` | String | Unique handle (constraint `user_username_unique`); fixed after registration |
| `User` | `email` | String | Unique address (constraint `user_email_unique`); editable in UC-4 |
| `User` | `name`, `name_lc` | String | Display name and its lowercase copy, used for search (text index) |
| `User` | `password_hash` | String | bcrypt hash of the password; the password itself is never stored |
| `User` | `bio`, `location` | String | Optional profile fields |
| `User` | `joined_at`, `updated_at` | DateTime | Registration time and time of the last profile edit |
| `User` | `source_id` | Integer | Original SNAP identifier (unique); absent for users who register in the application |
| `User` | `source` | String | `snap` for loaded users and `app` for registered users |
| `Circle` | `circle_id` | String | Unique identifier of the form `<ego>:<line>` (constraint `circle_id_unique`) |
| `Circle` | `name`, `source_label`, `owner_source_id` | String, Integer | Display name, original SNAP list label, and SNAP identifier of the list owner |

### B. Relationship Types

Table: Relationship types

| Type | Direction | Properties | Meaning |
|---|---|---|---|
| `FOLLOWS` | `(:User)-[:FOLLOWS]->(:User)` | `since: DateTime` | The start user follows the end user. The relationship is directional: the users a person follows and the users who follow that person are traversals in opposite directions. |
| `IN_CIRCLE` | `(:User)-[:IN_CIRCLE]->(:Circle)` | none | The user is a member of the circle, a Twitter list from the dataset. |

### C. Constraints and Indexes

Four uniqueness constraints, on `User.username`, `User.email`, `User.source_id`, and `Circle.circle_id`, guarantee identity and support constant-time lookups, and two text indexes on `User.name_lc` and `User.username` support substring search. Neo4j Community Edition does not enforce property existence, so the application validates every required field before each write.

### D. Mapping of Use Cases to Graph Patterns

Table V shows the graph pattern on which each group of use cases relies. Every pattern is expressed directly in Cypher, so that traversal and matching are performed by the database rather than by application code.

Table: Graph patterns used by the use cases

| Use cases | Graph pattern |
|---|---|
| UC-1 to UC-4 | Properties of one `User` node, located through the unique `username` |
| UC-5, UC-6 | Creation or deletion of one relationship `(me)-[:FOLLOWS]->(target)` |
| UC-7 | `(me)-[:FOLLOWS]->(u)` for following; `(u)-[:FOLLOWS]->(me)` for followers |
| UC-8 | `(a)-[:FOLLOWS]->(m)<-[:FOLLOWS]-(b)`: users followed by both `a` and `b` |
| UC-9 | `(me)-[:FOLLOWS]->(mid)-[:FOLLOWS]->(rec)`: paths of exactly two hops |
| UC-10 to UC-12 | Scans of `User` nodes; popularity counts incoming `FOLLOWS` relationships |
| UC-13 | `shortestPath((a)-[:FOLLOWS*1..4]->(b))`: a directed path of at most four hops |

## IV. Dataset Information

### A. Dataset Identification

Table: Dataset identification

| Field | Value |
|---|---|
| Dataset name | ego-Twitter (Social circles: Twitter) |
| Source | Stanford Network Analysis Project (SNAP), Stanford University [2] |
| Dataset URL | https://snap.stanford.edu/data/ego-Twitter.html |
| Archive URL | https://snap.stanford.edu/data/twitter.tar.gz |
| Reference | J. McAuley and J. Leskovec [1] |

The ego-Twitter dataset was collected from public Twitter data by McAuley and Leskovec to study social circles [1]. It consists of 973 ego networks. Each ego network is centered on one Twitter user, the ego, and records the directed follow relationships among the accounts that the ego follows, together with the ego's Twitter lists, which the dataset calls circles. The complete dataset contains 81,306 users and 1,768,149 directed edges. Users are identified only by numeric identifiers; the anonymized profile features included in the archive are not used in this project.

The dataset was selected because Twitter follows are directed, which matches the follow model of the assignment: the lists of following and followers in UC-7 are genuinely different, and the paths of UC-13 have a direction. The circles provide a second node type with real provenance.

### B. Dataset Size

The final database was counted with the `VERIFY_COUNTS` query at the time this report was built. Table VII reports the counts per label and relationship type, and Table VIII compares the totals with the required minimums.

Table: Live counts returned by VERIFY_COUNTS

| Field | Value |
|---|---|
| `users` | 3,187 |
| `follows` | 60,991 |
| `circles` | 86 |
| `memberships` | 1,299 |

Table: Final database size compared with the required minimums

| Measure | Final database | Required minimum |
|---|---|---|
| Nodes | 3,273 (3,187 `User` and 86 `Circle`) | 1,000 |
| Relationships | 62,290 (60,991 `FOLLOWS` and 1,299 `IN_CIRCLE`) | 5,000 |

Both minimums are exceeded by public data alone. No synthetic users or synthetic relationships were therefore added.

### C. Data Preparation

The preprocessing script, `scripts/preprocess.py`, converts the raw archive into four CSV files. The process is deterministic: given the same archive, it produces byte-identical output.

*Integrity verification.* The script `scripts/download_dataset.py` downloads `twitter.tar.gz`, verifies its SHA-256 digest against the expected value, and extracts it while rejecting unsafe paths. The digest recorded for this build is `5ed7b52a8013a1a1d43301a5414dfcb844e50cb4e2fb8dc801a7bef399552bb0`.

*Filtering.* Ego networks are processed in ascending numeric order until both the minimum of 1,000 users and the minimum of 5,000 follow relationships are met. This selects 23 of the 973 ego networks, which exceeds both minimums while keeping the database small enough to load in seconds.

*Transformation.* An `.edges` file lists the follow relationships among the accounts that an ego follows. The dataset documentation states that the ego follows every account in its file, so the script adds these ego-to-account relationships: 3,420 relationships, in addition to the 60,204 read directly from the files. These relationships are derived from the documented meaning of the data rather than generated.

*Cleaning.* The script removed 8 self-follows, 2,625 duplicate relationships, and 0 relationships whose endpoints lay outside the selected users.

*Circles.* The script parsed 107 circles from the `.circles` files, retained only members within the selected subset, and discarded the 21 circles left with fewer than three members. In total, 2,281 users belong to no circle.

*Conversion for Neo4j.* The output is written as sorted CSV files with fixed headers, namely `users.csv`, `follows.csv`, `circles.csv`, and `memberships.csv`, together with `preprocess_log.json`, which records every count and the SHA-256 digest of every file so that the loader can verify its input.

*Synthetic attributes.* The dataset provides no names or other descriptive attributes, so the team generated them with the Faker library [6], version `40.54.0`, locale `en_US`, and fixed seed `157`. Table IX identifies the origin of every element of the database.

Table: Origin of the data

| Data | Origin | Detail |
|---|---|---|
| User identities (`source_id`) | Public (SNAP) | Numeric Twitter identifiers from the selected ego networks |
| `FOLLOWS` relationships | Public (SNAP) | Follow relationships from the `.edges` files |
| Ego-to-account `FOLLOWS` relationships | Derived from SNAP | Reconstructed from the documented meaning of the files |
| `Circle` nodes and `IN_CIRCLE` relationships | Public (SNAP) | Twitter lists from the `.circles` files, filtered to the subset; the original label is kept in `source_label` |
| Names, usernames, emails, biographies, locations | Synthetic (team) | Generated with Faker; emails use the reserved domain `example.com` |
| `joined_at` and `FOLLOWS.since` timestamps | Synthetic (team) | Deterministic values within fixed bounds |
| Circle display names | Synthetic (team) | Owner's generated username and list number, for example `@kelly.p_0205's list 9` |
| Passwords of loaded users | Synthetic (team) | One shared demonstration password, stored only as a bcrypt hash |

Every node and relationship in the database originates from SNAP; only descriptive attributes were generated by the team.

### D. Data Loading

Fig. 2 summarizes the pipeline. The loader, `scripts/load_data.py`, reads the CSV files and writes them to Neo4j through the official Neo4j Python driver [4]. Before writing, it verifies the digest, header, row count, and relationship endpoints of every file against `preprocess_log.json`. It then creates the constraints and indexes and sends the rows in parameterized `UNWIND` batches of 1,000. All loading queries use `MERGE`, so repeating a load cannot create duplicates, and every batch carries a load token so that an interrupted load can be removed without affecting other data. Finally, the loader compares the result of `VERIFY_COUNTS` with the preprocessing log and fails if they differ. To protect existing data, the loader refuses to write into a non-empty database unless it is reset explicitly.

![Data pipeline: the SNAP archive is downloaded and verified, preprocessed into CSV files, loaded into Neo4j in parameterized batches, and verified by counting.](diagrams/pipeline.png)

The constraints and the text index on names are created before any data is loaded:

```cypher
// CREATE_USER_USERNAME_CONSTRAINT
CREATE CONSTRAINT user_username_unique IF NOT EXISTS
FOR (u:User) REQUIRE u.username IS UNIQUE
```

```cypher
// CREATE_USER_EMAIL_CONSTRAINT
CREATE CONSTRAINT user_email_unique IF NOT EXISTS
FOR (u:User) REQUIRE u.email IS UNIQUE
```

```cypher
// CREATE_USER_NAME_TEXT_INDEX
CREATE TEXT INDEX user_name_lc_text IF NOT EXISTS
FOR (u:User) ON (u.name_lc)
```

The four primary loading queries each run once per batch, with the parameter `$rows` holding up to 1,000 rows:

```cypher
// LOAD_USERS
UNWIND $rows AS row
MERGE (u:User {source_id: row.source_id})
SET u.username = row.username,
    u.email = row.email,
    u.name = row.name,
    u.name_lc = row.name_lc,
    u.password_hash = row.password_hash,
    u.bio = row.bio,
    u.location = row.location,
    u.joined_at = datetime(row.joined_at),
    u.source = 'snap',
    u.load_token = $load_token
RETURN count(*) AS loaded
```

```cypher
// LOAD_FOLLOWS
UNWIND $rows AS row
MATCH (a:User {source_id: row.src})
MATCH (b:User {source_id: row.dst})
MERGE (a)-[r:FOLLOWS]->(b)
ON CREATE SET r.since = datetime(row.since)
SET r.load_token = $load_token
RETURN count(*) AS loaded
```

```cypher
// LOAD_CIRCLES
UNWIND $rows AS row
MERGE (c:Circle {circle_id: row.circle_id})
SET c.name = row.name,
    c.source_label = row.source_label,
    c.owner_source_id = row.owner_source_id,
    c.source = 'snap',
    c.load_token = $load_token
RETURN count(*) AS loaded
```

```cypher
// LOAD_MEMBERSHIPS
UNWIND $rows AS row
MATCH (u:User {source_id: row.source_id})
MATCH (c:Circle {circle_id: row.circle_id, source: 'snap'})
MERGE (u)-[r:IN_CIRCLE]->(c)
SET r.load_token = $load_token
RETURN count(*) AS loaded
```

The final counts are verified with the following query, which also produced Table VII:

```cypher
// VERIFY_COUNTS
RETURN count { (:User) } AS users,
       count { (:Circle) } AS circles,
       count { ()-[:FOLLOWS]->() } AS follows,
       count { ()-[:IN_CIRCLE]->() } AS memberships
```

## V. Use Case Evidence

### A. Evidence Methodology

All screenshots in this section were captured from the running application connected to the database described in Section IV; none were taken from the Neo4j Browser. Most screenshots show the web interface, and three show the console interface. Each page of the web interface displays its use-case number above the page title, and each console screen displays it in its frame title.

Registration was demonstrated with a new account, Jordan Rivera (`@jordan.rivera`), which was used in UC-1 to UC-6, UC-8, and UC-10 to UC-13. The account joined two circles during registration. Before the login and profile screenshots were taken, it followed three popular users (`@vincent.b_0437`, `@dillon.c_0691`, and `@katie.h_0036`) and was followed by two dataset users (`@cheryl.w_0000` and `@brianna.b_1906`), so that its profile reflects realistic activity. The account was deleted afterwards, and the counts in Section IV-B therefore contain only dataset users. The remaining screenshots show the dataset users `@mark.w_0208`, `@taylor.r_0093`, and `@cheryl.w_0000`.

A use case may execute several queries, such as checks that a user exists; the primary queries are listed for each use case. The console can display every query that an action executed, with its parameters and row count, when its Show Cypher mode is enabled, as shown in Figs. 11 and 21.

### B. UC-1: User Registration

*Requirement.* A new user registers by providing a name, username, email address, and password, and optionally a biography. The user is stored in Neo4j, and registration with a username that is already in use is rejected.

*Implementation.* The registration form collects the required fields, the password twice for confirmation, an optional biography, and up to three optional circles. The service validates every field, checks the username and email address for conflicts, hashes the password with bcrypt [5], and creates the `User` node together with its circle memberships in one write transaction.

![UC-1, web interface: the dashboard displayed immediately after registration. The new account Jordan Rivera follows no one and has no followers, and it is already a member of the two circles selected in the registration form.](screenshots/uc01-registered.png)

![UC-1, web interface: a second registration with the username jordan.rivera is rejected with the message "Username is already taken," and no user is created.](screenshots/uc01-duplicate.png)

*Primary Cypher queries.*

```cypher
// CHECK_REGISTRATION_CONFLICTS
OPTIONAL MATCH (a:User {username: $username})
OPTIONAL MATCH (b:User {email: $email})
RETURN a IS NOT NULL AS username_taken,
       b IS NOT NULL AS email_taken
```

```cypher
// CREATE_USER_WITH_CIRCLES
CREATE (u:User {
  username: $username,
  email: $email,
  name: $name,
  name_lc: toLower($name),
  password_hash: $password_hash,
  bio: $bio,
  location: $location,
  joined_at: datetime(),
  source: 'app'
})
WITH u, $circle_ids AS circle_ids
CALL (u, circle_ids) {
  MATCH (c:Circle)
  WHERE c.circle_id IN circle_ids
  WITH c ORDER BY c.circle_id ASC
  RETURN collect(c) AS circles
}
FOREACH (circle IN circles | MERGE (u)-[:IN_CIRCLE]->(circle))
RETURN u.username AS username, u.name AS name
```

*Result.* The conflict check executes before any write. In Fig. 4 it detected that the username was already taken, and the application reported the conflict without creating a node. The uniqueness constraint on `username` prevents duplicates even when two registrations are submitted concurrently.

### C. UC-2: User Login

*Requirement.* A registered user logs in with a username and password; valid credentials grant access, and invalid credentials produce an appropriate error message.

*Implementation.* The service retrieves the stored password hash for the username and verifies the supplied password with bcrypt.

![UC-2, web interface: an incorrect password is rejected with the message "Invalid username or password."](screenshots/uc02-invalid.png)

![UC-2, web interface: with the correct password, the user is authenticated and the dashboard shows 3 users followed, 2 followers, 2 circles, and a two-hop recommendation.](screenshots/uc02-login.png)

*Primary Cypher query.*

```cypher
// GET_AUTH_BY_USERNAME
MATCH (u:User {username: $username})
RETURN u.password_hash AS password_hash, u.name AS name
```

*Result.* Only the password hash and the display name are read. Unknown usernames and incorrect passwords produce the same message and the same verification time, so the response does not reveal which accounts exist.

### D. UC-3: View Profile

*Requirement.* A logged-in user views their own name, username, email address, and biography; the password is not displayed.

*Implementation.* The profile page displays the profile fields together with counts of following, followers, and circles, all computed from the graph.

![UC-3, web interface: the profile of Jordan Rivera shows the name, the username @jordan.rivera, the email address, the biography, 3 users followed, 2 followers, and the 2 circles. Neither the password nor its hash is displayed.](screenshots/uc03-profile.png)

*Primary Cypher query.*

```cypher
// GET_PROFILE
MATCH (u:User {username: $username})
CALL (u) {
  MATCH (u)-[:IN_CIRCLE]->(c:Circle)
  WITH c ORDER BY c.name ASC, c.circle_id ASC
  RETURN collect(c.name) AS circle_names
}
RETURN u.username AS username, u.name AS name, u.email AS email,
       u.bio AS bio, u.location AS location, u.joined_at AS joined_at,
       circle_names[..5] AS circles, size(circle_names) AS circle_count,
       count { (u)-[:FOLLOWS]->(:User) } AS following_count,
       count { (:User)-[:FOLLOWS]->(u) } AS followers_count
```

*Result.* The query returns only display fields and counts computed from outgoing `FOLLOWS`, incoming `FOLLOWS`, and `IN_CIRCLE` relationships. The property `password_hash` is never selected and therefore cannot reach the page.

### E. UC-4: Edit Profile

*Requirement.* A logged-in user updates their name, email address, and biography; the username remains unchanged, and the update is stored in Neo4j.

*Implementation.* The edit form presents the editable fields and shows the username as a read-only field. A new email address is checked against all other users before the update is written.

![UC-4, web interface: the edit form with a new name, email address, and biography. The username field is read-only and labeled "Cannot be changed."](screenshots/uc04-form.png)

![UC-4, web interface: after the update, the profile shows the new name "Jordan A. Rivera," the new email address jordan.a.rivera@example.com, and the new biography, while the username is unchanged.](screenshots/uc04-updated.png)

*Primary Cypher queries.*

```cypher
// CHECK_EMAIL_IN_USE
MATCH (other:User {email: $email})
WHERE other.username <> $username
RETURN count(other) > 0 AS taken
```

```cypher
// UPDATE_PROFILE
MATCH (u:User {username: $username})
SET u.name = coalesce($name, u.name),
    u.name_lc = toLower(coalesce($name, u.name)),
    u.email = coalesce($email, u.email),
    u.bio = coalesce($bio, u.bio),
    u.location = coalesce($location, u.location),
    u.updated_at = datetime()
RETURN u.username AS username
```

*Result.* The update writes only the fields that were supplied, using `coalesce` to retain the others, and records the time of the change in `updated_at`. The query does not reference `username`, which therefore cannot change.

### F. UC-5: Follow Another User

*Requirement.* A logged-in user follows another user selected from the recommendations (UC-9), the list of all users (UC-10), search results (UC-11), or the list of popular users (UC-12). Attempts to follow oneself or a user who is already followed produce an error and create no relationship.

*Implementation.* Each of the four lists provides a follow action, as Figs. 15 to 18 show. The console provides the same action, which also allows the error cases to be demonstrated, since the web interface does not offer a follow button for the current user or for users who are already followed.

![UC-5, web interface: the user follows @mark.w_0208 from the search results; a confirmation is displayed and the button changes to "Following."](screenshots/uc05-follow.png)

![UC-5, console interface with Show Cypher enabled: following oneself produces "you cannot follow yourself," and following an already followed user produces "you already follow @alexander.m_0105." Neither attempt creates a relationship.](screenshots/console-uc05-errors.png)

*Primary Cypher query.*

```cypher
// FOLLOW_USER
MATCH (me:User {username: $me}), (target:User {username: $target})
WHERE me <> target
MERGE (me)-[r:FOLLOWS]->(target)
ON CREATE SET r.since = datetime()
RETURN r.since AS since
```

*Result.* `MERGE` creates the directed `FOLLOWS` relationship only if it does not already exist, and the condition `me <> target` excludes self-follows. The service inspects the number of relationships created: a value of zero indicates an existing follow and produces the error shown in Fig. 11. Self-follows are rejected before any query is executed.

### G. UC-6: Unfollow a User

*Requirement.* A logged-in user unfollows a user whom they follow, and the relationship is removed from Neo4j.

![UC-6, web interface: the user unfollows @taylor.r_0093; a confirmation is displayed and the button reverts to "Follow."](screenshots/uc06-unfollow.png)

*Primary Cypher query.*

```cypher
// UNFOLLOW_USER
MATCH (me:User {username: $me})-[r:FOLLOWS]->(target:User {username: $target})
DELETE r
```

*Result.* Only the single directed relationship from the user to the target is deleted. If no such relationship exists, the service reports that the user was not following the target.

### H. UC-7: View Following and Followers

*Requirement.* A logged-in user views two separate lists: the users they follow and the users who follow them.

![UC-7, web interface: @mark.w_0208 follows 102 users (left) and has 175 followers (right). The demonstration account, which followed this user in Fig. 10, appears in the list of followers; the label "Mutual" marks users who follow each other.](screenshots/uc07-connections.png)

*Primary Cypher queries.*

```cypher
// GET_FOLLOWING
MATCH (me:User {username: $username})-[r:FOLLOWS]->(u:User)
RETURN u.username AS username, u.name AS name, u.location AS location,
       r.since AS since,
       EXISTS { (u)-[:FOLLOWS]->(me) } AS follows_back
ORDER BY since DESC, username ASC
SKIP $skip LIMIT $limit
```

```cypher
// GET_FOLLOWERS
MATCH (u:User)-[r:FOLLOWS]->(me:User {username: $username})
RETURN u.username AS username, u.name AS name, u.location AS location,
       r.since AS since,
       EXISTS { (me)-[:FOLLOWS]->(u) } AS i_follow_back
ORDER BY since DESC, username ASC
SKIP $skip LIMIT $limit
```

*Result.* The two queries traverse the same relationship type in opposite directions, which keeps the lists separate. The follower count of 175 consists of 174 dataset users and the demonstration account. Both lists are paginated.

### I. UC-8: Mutual Connections

*Requirement.* Given two users, the system displays the users followed by both of them, using graph pattern matching rather than comparison in application code.

*Implementation.* The page accepts two usernames; the first defaults to the logged-in user, so that the user may compare themselves with another user or compare any two users.

![UC-8, web interface: @mark.w_0208 and @taylor.r_0093 both follow 66 users. The label in the upper right indicates that the two users also follow each other.](screenshots/uc08-mutual.png)

*Primary Cypher queries.*

```cypher
// GET_MUTUAL_FOLLOWING
MATCH (me:User {username: $me})-[:FOLLOWS]->(m:User)<-[:FOLLOWS]-(other:User {username: $other})
RETURN m.username AS username, m.name AS name, m.location AS location
ORDER BY m.name ASC, m.username ASC
SKIP $skip LIMIT $limit
```

```cypher
// COUNT_MUTUAL_FOLLOWING
MATCH (me:User {username: $me})-[:FOLLOWS]->(m:User)<-[:FOLLOWS]-(other:User {username: $other})
RETURN count(DISTINCT m) AS total
```

*Result.* A single pattern, `(a)-[:FOLLOWS]->(m)<-[:FOLLOWS]-(b)`, finds every user `m` followed by both users, so the matching is performed entirely by Neo4j. The count query returns the total of 66, and the list is displayed in pages of 15.

### J. UC-9: Friend Recommendations

*Requirement.* Recommendations are based on follow paths of exactly two hops: if the logged-in user follows A and A follows B, then B is recommended. The results exclude the logged-in user and users already followed, list each user once, and exclude users reachable only through longer paths.

![UC-9, web interface: recommendations for @mark.w_0208. Each card lists users followed by Mark who follow the recommended user; "35 paths" indicates that 35 distinct two-hop paths lead to Brittany Atkinson.](screenshots/uc09-recommendations.png)

*Primary Cypher query.*

```cypher
// RECOMMEND_BY_NETWORK
MATCH (me:User {username: $username})-[:FOLLOWS]->(mid:User)-[:FOLLOWS]->(rec:User)
WHERE rec <> me AND NOT (me)-[:FOLLOWS]->(rec)
WITH rec, mid ORDER BY mid.username ASC
WITH rec, count(DISTINCT mid) AS score, collect(DISTINCT mid.username)[..3] AS via
RETURN rec.username AS username,
       rec.name AS name,
       rec.location AS location,
       count { (:User)-[:FOLLOWS]->(rec) } AS followers,
       score,
       via
ORDER BY score DESC, followers DESC, username ASC
LIMIT $limit
```

*Result.* The pattern `(me)-[:FOLLOWS]->(mid)-[:FOLLOWS]->(rec)` matches paths of exactly two hops, so longer paths are never considered. The condition `rec <> me` excludes the user, and `NOT (me)-[:FOLLOWS]->(rec)` excludes users who are already followed. Aggregation on `rec` lists each candidate once regardless of the number of paths that reach it, and `count(DISTINCT mid)` ranks the candidates by that number. The user @mark.w_0208 has 253 distinct two-hop candidates, of which the ten with the most paths are displayed.

### K. UC-10: View All Users

*Requirement.* A logged-in user views the list of all users, including themselves and users they already follow, with at least the name and username of each.

![UC-10, web interface: the user directory, sorted by username, which contained 3,188 users during the demonstration, including the demonstration account. The demonstration account is marked "You," and @jordan.w_0344, whom it follows, is marked "Following." Rows 1501 to 1518 of the page are omitted from the image.](screenshots/uc10-all-users.png)

*Primary Cypher query.*

```cypher
// GET_ALL_USERS
MATCH (u:User)
RETURN u.username AS username, u.name AS name, u.location AS location,
       count { (:User)-[:FOLLOWS]->(u) } AS followers,
       u.username = $me AS is_me,
       EXISTS { (:User {username: $me})-[:FOLLOWS]->(u) } AS i_follow
ORDER BY username ASC
SKIP $skip LIMIT $limit
```

*Result.* The query returns every user with name, username, follower count, and flags that indicate the current user and the users the current user follows, in pages of 25. Each row offers a follow or unfollow action, so the list also serves UC-5, and it provides the usernames needed for UC-13.

### L. UC-11: Search Users

*Requirement.* A logged-in user searches for other users by name or username, with full or partial matching.

![UC-11, web interface: a search for "mar" matches names, such as Mark Weber and Margaret Mitchell, and usernames, such as @mary.g_2112. Each result shows the follower count and a follow action.](screenshots/uc11-search.png)

*Primary Cypher query.*

```cypher
// SEARCH_USERS
MATCH (u:User)
WHERE u.username <> $me
  AND (u.name_lc CONTAINS $q OR u.username CONTAINS $q)
WITH u,
     count { (:User)-[:FOLLOWS]->(u) } AS followers,
     CASE WHEN u.username STARTS WITH $q OR u.name_lc STARTS WITH $q THEN 0 ELSE 1 END AS rank
RETURN u.username AS username, u.name AS name, u.location AS location, followers,
       EXISTS { (:User {username: $me})-[:FOLLOWS]->(u) } AS i_follow
ORDER BY rank, followers DESC, username ASC
LIMIT $limit
```

*Result.* The search term is converted to lowercase and matched with `CONTAINS` against `name_lc` and `username`, so both full and partial matches succeed without regard to case. Prefix matches are ranked first, followed by follower count, and the current user is excluded. The term "mar" matches 149 users, of which the first 20 are displayed.

### M. UC-12: Explore Popular Users

*Requirement.* The application displays the most-followed users, ranked by follower count with the most-followed first.

![UC-12, web interface: the ten most-followed users ranked by follower count. @mark.w_0208 leads with 175 followers (174 dataset users and the demonstration account), followed by @taylor.r_0093 with 170.](screenshots/uc12-popular.png)

*Primary Cypher query.*

```cypher
// GET_POPULAR_USERS
MATCH (u:User)
WHERE NOT u.username IN $exclude
WITH u, count { (:User)-[:FOLLOWS]->(u) } AS followers
RETURN u.username AS username, u.name AS name, u.location AS location, followers
ORDER BY followers DESC, username ASC
LIMIT $limit
```

*Result.* Popularity is the number of incoming `FOLLOWS` relationships, computed with a `COUNT` subquery and sorted in descending order; ties are broken by username so that the order is stable.

### N. UC-13: Find Degrees of Separation

*Requirement.* A logged-in user enters two usernames, and the system finds the shortest directed follow path from the first user to the second, up to a maximum of four hops, or reports that no connection exists within that limit.

![UC-13, web interface: the shortest path from @cheryl.w_0000 to @philip.p_2512 is cheryl.w_0000 → brianna.b_1906 → derrick.r_2924 → philip.p_2512, so the degree of separation is 3.](screenshots/uc13-path.png)

![UC-13, web interface: no directed path from @mark.w_0208 to @cheryl.w_0000 exists within four hops, and the application reports that no connection was found within that limit.](screenshots/uc13-no-path.png)

![UC-13, console interface with Show Cypher enabled: the same three-hop path computed from the console, followed by the shortestPath query that produced it.](screenshots/console-uc13.png)

*Primary Cypher query.*

```cypher
// FIND_SHORTEST_FOLLOW_PATH
MATCH (source:User {username: $source}), (target:User {username: $target})
MATCH path = shortestPath((source)-[:FOLLOWS*1..4]->(target))
RETURN [node IN nodes(path) | {username: node.username, name: node.name}] AS users,
       length(path) AS hops
```

*Result.* The function `shortestPath` with the directed pattern `-[:FOLLOWS*1..4]->` returns a shortest path of one to four hops that follows each relationship only in its own direction. The degree of separation equals the number of relationships in the path, which is three in Fig. 19. Because follows are directional, a path from one user to another does not imply a path in the reverse direction, and Fig. 20 shows a pair of users with no path within four hops.

## VI. System Architecture

The application is organized in layers, which separate the interfaces from the business logic and the business logic from the database, as Fig. 22 and Table X show.

![Architecture of Cypher Circle. The console and web interfaces call a shared service layer; the services use the named queries in queries.py, and db.py is the only module that communicates with Neo4j.](diagrams/architecture.png)

Table: Organization of the source code

| Layer | Files | Responsibility |
|---|---|---|
| Interfaces | `cli.py`, `web.py`, `web_templates/` | Collect input, call services, and present results; contain no Cypher |
| Services | `auth_service.py`, `profile_service.py`, `graph_service.py`, `search_service.py`, `startup_service.py`, `viz_service.py` | Validate input, apply the rules of each use case, and return Python dataclasses |
| Queries | `queries.py` | Every Cypher statement, as a named, parameterized constant [3] |
| Database access | `db.py`, `config.py`, `errors.py` | Driver sessions, read and write transactions, translation of driver errors, and the query log used by Show Cypher |
| Data pipeline | `scripts/download_dataset.py`, `scripts/preprocess.py`, `scripts/load_data.py` | Construction and loading of the dataset (Section IV) |

Because both interfaces use the same services, every use case behaves identically in the console and in the web application [7]. Invalid input, such as an empty name, a malformed email address, an unknown user, or a duplicate follow, is reported as a concise message rather than an error trace, and so is an unavailable database.

## VII. Security and Correctness

Passwords are hashed with bcrypt [5] and are never stored in plain text, displayed, placed in the session, or written to logs; the Show Cypher view masks every parameter whose name contains "password." All Cypher statements receive user input through parameters, and no query is constructed by concatenating strings. Every action is performed on behalf of the authenticated user taken from the session, so a request cannot act for another user. The web application protects every form with a CSRF token, redirects only within the site, and escapes all user-supplied text. The uniqueness constraints in Neo4j enforce, at the database level, the application's checks for duplicate usernames and email addresses.

## VIII. Testing and Verification

The report generator executes the unit test suite before building this document, with the following result: 143 passed, 7 deselected.

A further seven integration tests run against a live Neo4j database loaded with the dataset. They exercise every use case end to end, including the restriction of recommendations to exactly two hops, the exclusion of three-hop candidates, the four-hop limit of the degrees of separation, and the errors for duplicate follows and self-follows. Continuous integration on GitHub runs the unit tests on every change and, in a separate workflow, starts Neo4j in Docker, downloads and loads the dataset, and runs the integration tests.

## IX. Reproducibility and Setup

The project requires Python 3.13, Docker Desktop, and `make`; the command `make data` requires internet access once, to download the 22 MB SNAP archive. The following commands, executed in the `source_code/` directory, reproduce the database described in this report:

```sh
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
make up      # start Neo4j 5.26 in Docker (creates .env from .env.example)
make data    # download the SNAP archive and preprocess it
make load    # load the graph into Neo4j and verify the counts
make web     # web interface at http://127.0.0.1:5000
make run     # console interface
```

Table XI lists the information needed to use the system. The README of the repository describes the resolution of common setup problems, such as an occupied port or a Docker daemon that is not running.

Table: Access information

| Item | Value |
|---|---|
| Neo4j user and password | `neo4j` / `cyphercircle-dev` (demonstration only; Neo4j accepts local connections only) |
| Neo4j Browser | http://localhost:7474 |
| Demonstration login | username `mark.w_0208`, password `cypher123` (shared by all loaded users) |
| Further demonstration users | `taylor.r_0093`, `cheryl.w_0000`; `make demo-info` lists them |

The submission archive is created with `make zip`, which writes `project.zip` containing `report.pdf` and the `source_code/` directory, and excludes downloaded data, virtual environments, caches, logs, and credentials.

## X. Limitations and Future Work

The database contains 23 of the 973 ego networks rather than the complete Twitter graph, so the absence of a follow relationship does not imply its absence in reality. Profile attributes are synthetic and describe no real person. Recommendations follow the two-hop rule required by UC-9; a production system would combine path counts with further signals such as shared circles or recent activity. The demonstration password is shared by all loaded users and is suitable only for local evaluation. Future work includes a hosted deployment, account recovery, privacy settings, and incremental maintenance of recommendations for larger graphs.

## XI. Conclusion

Cypher Circle demonstrates that the central operations of a social network map directly onto a property graph. Following, unfollowing, the separation of followers from following, mutual connections, two-hop recommendations, and degrees of separation are each expressed as a single Cypher pattern over two node labels and two relationship types, with no relationship comparison in application code. The SNAP ego-Twitter dataset supplied a real directed network of 3,273 nodes and 62,290 relationships, and deterministic enrichment made it usable while keeping public and generated data clearly distinguished. Both interfaces implement all thirteen use cases over one service layer, and automated tests and continuous integration verify the behavior against a live database.

## References

[1] J. McAuley and J. Leskovec, "Learning to discover social circles in ego networks," in *Advances in Neural Information Processing Systems 25 (NIPS)*, 2012, pp. 539–547.

[2] J. Leskovec and A. Krevl, "SNAP Datasets: Stanford large network dataset collection," Jun. 2014. [Online]. Available: https://snap.stanford.edu/data

[3] Neo4j, Inc., "Neo4j Cypher Manual, version 5." [Online]. Available: https://neo4j.com/docs/cypher-manual/5/

[4] Neo4j, Inc., "Neo4j Python Driver Manual, version 5." [Online]. Available: https://neo4j.com/docs/python-manual/5/

[5] N. Provos and D. Mazières, "A future-adaptable password scheme," in *Proc. USENIX Annual Technical Conference, FREENIX Track*, 1999, pp. 81–91.

[6] D. Faraglia et al., "Faker: A Python package that generates fake data." [Online]. Available: https://faker.readthedocs.io/

[7] Pallets Projects, "Flask documentation." [Online]. Available: https://flask.palletsprojects.com/

## Appendix: Network Visualization

In addition to the thirteen required use cases, both interfaces can render the follow network of the logged-in user as an interactive, self-contained HTML page, shown in Fig. 23.

![Follow network of @mark.w_0208. Node colors distinguish users followed by Mark, users who follow Mark, and mutual follows.](screenshots/extra-visualization.png)
