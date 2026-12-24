DROP TABLE IF EXISTS students;

CREATE TABLE students (id INTEGER, name VARCHAR, age INTEGER);

INSERT INTO
    students
VALUES
    (1, 'Alice', 18),
    (2, 'Bob', 20),
    (3, 'Charlie', 19);

SELECT
    *
FROM
    students;