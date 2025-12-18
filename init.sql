-- MariaDB 초기화 스크립트
CREATE DATABASE IF NOT EXISTS playlist DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
USE playlist;

-- users
CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(255) NOT NULL UNIQUE,
  pwd VARCHAR(255) NOT NULL
);

-- playlist
CREATE TABLE IF NOT EXISTS playlist (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  playlist_name VARCHAR(255) NOT NULL,
  is_open TINYINT(1) DEFAULT 1,
  FOREIGN KEY (user_id) REFERENCES users(id)
);

-- playlist_track
CREATE TABLE IF NOT EXISTS playlist_track (
  id INT AUTO_INCREMENT PRIMARY KEY,
  playlist_id INT NOT NULL,
  track_id VARCHAR(255) NOT NULL,
  FOREIGN KEY (playlist_id) REFERENCES playlist(id),
  UNIQUE (playlist_id, track_id)  
);

-- 유저 컬럼 추가(OAuth)
ALTER TABLE users
ADD COLUMN provider VARCHAR(20) NOT NULL DEFAULT 'local',
ADD COLUMN provider_id VARCHAR(100) NULL;

ALTER TABLE users
MODIFY pwd VARCHAR(255) NULL;
