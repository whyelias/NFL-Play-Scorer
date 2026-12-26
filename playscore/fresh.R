# Builds play-by-play for games that aren't in nflverse's nightly file yet, from the raw
# files playscore/fresh.py downloaded, with nflverse's own package:
#
#   Rscript playscore/fresh.R <folder with <season>/<game_id>.rds> <output.parquet>
#
# A game that can't be built, or hadn't ended when its file was made, is left out:
# the nightly file has it by the next morning.
args <- commandArgs(trailingOnly = TRUE)
raw <- args[1]
options(nflfastR.verbose = FALSE)
schedule <- nflreadr::load_schedules()

build <- function(file) {
  id <- tools::file_path_sans_ext(basename(file))
  tryCatch({
    game <- readRDS(file)$data$viewer$gameDetail
    if (!any(grepl("^END GAME", game$plays$playDescription))) stop("it hasn't ended in the raw file")
    # The schedule can get the final score later than this file, and the last play's
    # win probability depends on it.
    row <- schedule$game_id == id
    schedule$home_score[row] <- game$homePointsTotal
    schedule$away_score[row] <- game$visitorPointsTotal
    schedule$result[row] <- game$homePointsTotal - game$visitorPointsTotal
    schedule$total[row] <- game$homePointsTotal + game$visitorPointsTotal
    plays <- nflfastR::build_nflfastR_pbp(id, dir = raw, games = schedule)
    if (nrow(plays) == 0) stop("it has no plays")
    message("Built ", id, ": ", nrow(plays), " plays")
    as.data.frame(plays)
  }, error = function(e) {
    message("Skipped ", id, ": ", conditionMessage(e))
    NULL
  })
}

games <- lapply(list.files(raw, "[.]rds$", recursive = TRUE, full.names = TRUE), build)
games <- Filter(Negate(is.null), games)
if (length(games) > 0) {
  arrow::write_parquet(data.table::rbindlist(games, use.names = TRUE, fill = TRUE), args[2])
}
