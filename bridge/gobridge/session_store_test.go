// Dump-3 defect 3: the whatsmeow session store dies on SQLITE_BUSY.
//
// The Go bridge opens whatsmeow.db with no busy_timeout (modernc
// sqlite defaults to 0: fail instantly on a lock) and no WAL, so a
// transient writer lock — e.g. a session save racing another write
// during a status reaction — fails the whole send with
// "database is locked (5) (SQLITE_BUSY)". A retry above the store
// would be wrong (the send may already have landed); the store
// itself must wait instead of failing.
package main

import (
	"database/sql"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestSessionStoreDSNHasBusyTimeoutAndWAL(t *testing.T) {
	dsn := sessionStoreDSN(filepath.Join(t.TempDir(), "whatsmeow.db"))
	if !strings.Contains(dsn, "busy_timeout") {
		t.Fatalf("DSN %q carries no busy_timeout — a transient lock fails the save", dsn)
	}
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		t.Fatalf("open: %v", err)
	}
	defer db.Close()
	if _, err := db.Exec("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)"); err != nil {
		t.Fatalf("create: %v", err)
	}
	var mode string
	if err := db.QueryRow("PRAGMA journal_mode").Scan(&mode); err != nil {
		t.Fatalf("journal_mode: %v", err)
	}
	if mode != "wal" {
		t.Fatalf("journal_mode = %q, want wal", mode)
	}
}

func TestSessionStoreDSNWaitsOutTransientLock(t *testing.T) {
	dsn := sessionStoreDSN(filepath.Join(t.TempDir(), "whatsmeow.db"))
	db1, err := sql.Open("sqlite", dsn)
	if err != nil {
		t.Fatalf("open db1: %v", err)
	}
	defer db1.Close()
	if _, err := db1.Exec("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)"); err != nil {
		t.Fatalf("create: %v", err)
	}
	db2, err := sql.Open("sqlite", dsn)
	if err != nil {
		t.Fatalf("open db2: %v", err)
	}
	defer db2.Close()
	tx, err := db2.Begin()
	if err != nil {
		t.Fatalf("begin: %v", err)
	}
	// The INSERT takes the write lock; it is held until Commit.
	if _, err := tx.Exec("INSERT INTO t (v) VALUES ('first')"); err != nil {
		t.Fatalf("locking insert: %v", err)
	}
	done := make(chan error, 1)
	go func() {
		_, err := db1.Exec("INSERT INTO t (v) VALUES ('second')")
		done <- err
	}()
	select {
	case err := <-done:
		t.Fatalf("write failed fast with %v — the store did not wait out the lock", err)
	case <-time.After(2 * time.Second):
		// Still waiting: good, the writer is patient.
	}
	if err := tx.Commit(); err != nil {
		t.Fatalf("commit: %v", err)
	}
	select {
	case err := <-done:
		if err != nil {
			t.Fatalf("write failed after the lock released: %v", err)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("write never landed after the lock released")
	}
}

func TestOldDSNFailsFastOnLock(t *testing.T) {
	// Pins the broken behaviour: the pre-fix DSN (foreign keys only,
	// no busy_timeout) fails at once with "database is locked".
	// This test documents WHY the DSN changed; it must keep passing.
	path := filepath.Join(t.TempDir(), "whatsmeow.db")
	old := "file:" + filepath.ToSlash(path) + "?_pragma=foreign_keys(1)"
	db1, err := sql.Open("sqlite", old)
	if err != nil {
		t.Fatalf("open db1: %v", err)
	}
	defer db1.Close()
	if _, err := db1.Exec("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)"); err != nil {
		t.Fatalf("create: %v", err)
	}
	db2, err := sql.Open("sqlite", old)
	if err != nil {
		t.Fatalf("open db2: %v", err)
	}
	defer db2.Close()
	tx, err := db2.Begin()
	if err != nil {
		t.Fatalf("begin: %v", err)
	}
	if _, err := tx.Exec("INSERT INTO t (v) VALUES ('first')"); err != nil {
		t.Fatalf("locking insert: %v", err)
	}
	defer tx.Rollback()
	_, err = db1.Exec("INSERT INTO t (v) VALUES ('second')")
	if err == nil {
		t.Fatal("old DSN write succeeded under lock — expected SQLITE_BUSY")
	}
	if !strings.Contains(strings.ToLower(err.Error()), "database is locked") {
		t.Fatalf("old DSN error = %v, want database is locked", err)
	}
}
